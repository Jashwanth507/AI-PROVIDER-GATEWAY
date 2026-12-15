"""Modular routing engine: specific-model, priority and controlled fallback.

Paid-request safety: a timeout is ambiguous (the provider may already have
charged), so it is never retried automatically. Connection errors, 429 and
temporary 5xx may fall back only when an explicit FALLBACK routing rule is
configured for the same model.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Model, Provider, ProviderStatus, RoutingRule
from app.models.enums import RoutingStrategy
from app.providers.base import (
    BaseProvider,
    ProviderKind,
    ProviderRequest,
    ProviderResponse,
    ProviderStreamEvent,
)
from app.providers.errors import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.registry import ProviderRegistry
from app.routing.health import CircuitBreakerRegistry
from app.services.pricing import get_active_price

logger = logging.getLogger(__name__)

_RETRYABLE_UNAVAILABLE_CODES = {
    "upstream_connection_error",
    "upstream_server_error",
    "upstream_insufficient_credit",
}


class RoutingError(Exception):
    def __init__(self, message: str, *, code: str = "routing_error") -> None:
        super().__init__(message)
        self.code = code


class ModelNotAvailableError(RoutingError):
    pass


class NoEligibleProviderError(RoutingError):
    pass


class StreamingNotSupportedError(RoutingError):
    pass


class RoutingExecutionError(RoutingError):
    def __init__(self, *, attempts: tuple, last_error: ProviderError | None):
        super().__init__(
            "All eligible providers failed", code="all_providers_failed"
        )
        self.attempts = attempts
        self.last_error = last_error


@dataclass(frozen=True)
class RouteCandidate:
    model: Model
    provider: Provider
    adapter: BaseProvider
    strategy: RoutingStrategy
    rule_priority: int


@dataclass(frozen=True)
class RouteAttempt:
    provider: str
    model: str
    success: bool
    error_type: str | None = None
    latency_ms: int | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.model,
            "success": self.success,
            "error_type": self.error_type,
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True)
class RouteResult:
    response: ProviderResponse
    strategy: str
    attempts: tuple[RouteAttempt, ...]

    @property
    def served_provider(self) -> str:
        return self.response.provider

    def metadata(self) -> dict[str, object]:
        return {
            "strategy": self.strategy,
            "attempts": [attempt.as_dict() for attempt in self.attempts],
        }


@dataclass(frozen=True)
class RouteStream:
    events: AsyncIterator[ProviderStreamEvent]
    strategy: str
    provider: str
    model: str


def is_retryable_provider_error(exc: ProviderError) -> bool:
    """Only failures known not to have completed a paid generation."""
    if isinstance(exc, ProviderRateLimitError):
        return True
    if isinstance(exc, ProviderUnavailableError):
        return exc.code in _RETRYABLE_UNAVAILABLE_CODES
    return False


class RoutingEngine:
    def __init__(
        self,
        *,
        session: Session,
        registry: ProviderRegistry,
        breakers: CircuitBreakerRegistry,
    ) -> None:
        self._session = session
        self._registry = registry
        self._breakers = breakers

    def resolve_candidates(
        self,
        *,
        tenant_id: uuid.UUID,
        requested_model: str,
        required_capabilities: set[str] | None = None,
    ) -> list[RouteCandidate]:
        rows = self._session.execute(
            select(Model, Provider)
            .join(Provider, Model.provider_id == Provider.id)
            .where(
                or_(
                    Model.model_name == requested_model,
                    Model.public_model_id == requested_model,
                )
            )
        ).all()

        if not rows:
            raise ModelNotAvailableError(
                f"Unknown model: {requested_model}", code="model_not_found"
            )

        active = [
            (model, provider) for model, provider in rows if model.is_active
        ]
        if not active:
            raise ModelNotAvailableError(
                "Model is disabled", code="model_disabled"
            )

        rules = self._session.scalars(
            select(RoutingRule).where(
                RoutingRule.tenant_id == tenant_id,
                RoutingRule.model_id.in_([model.id for model, _ in active]),
                RoutingRule.is_active.is_(True),
            )
        ).all()
        rule_map = {(rule.model_id, rule.provider_id): rule for rule in rules}

        is_production = settings.app_env.strip().lower() == "production"
        candidates: list[RouteCandidate] = []

        for model, provider in active:
            if provider.status != ProviderStatus.ACTIVE:
                continue

            if required_capabilities and not required_capabilities.issubset(
                set(model.capabilities or [])
            ):
                continue

            if not self._registry.is_registered(provider.provider_type):
                continue
            if not self._registry.is_configured(provider.provider_type):
                continue

            adapter = self._registry.get(provider.provider_type)
            if is_production and adapter.provider_kind is ProviderKind.MOCK:
                continue

            rule = rule_map.get((model.id, provider.id))
            candidates.append(
                RouteCandidate(
                    model=model,
                    provider=provider,
                    adapter=adapter,
                    strategy=rule.routing_strategy
                    if rule is not None
                    else RoutingStrategy.PRIORITY,
                    rule_priority=rule.priority
                    if rule is not None
                    else provider.priority,
                )
            )

        # Platform routing config (admin console): provider order overrides
        # rule/provider priority, and the default strategy applies only to
        # candidates without an explicit routing rule.
        from dataclasses import replace as _replace

        from app.services.routing_config import get_or_create_config

        routing_config = get_or_create_config(self._session)
        if routing_config.enabled and candidates:
            order = (routing_config.provider_order or {}).get(requested_model) or []
            if order:
                positions = {
                    str(provider_id): index
                    for index, provider_id in enumerate(order)
                }
                candidates = [
                    _replace(candidate, rule_priority=positions[str(candidate.provider.id)])
                    if str(candidate.provider.id) in positions
                    else candidate
                    for candidate in candidates
                ]
            if routing_config.default_strategy in (
                "priority",
                "cheapest",
                "fallback",
            ):
                strategy_override = RoutingStrategy(
                    routing_config.default_strategy
                )
                candidates = [
                    _replace(candidate, strategy=strategy_override)
                    if (candidate.model.id, candidate.provider.id) not in rule_map
                    else candidate
                    for candidate in candidates
                ]

        # An explicit rule pins the provider: if the pinned provider is
        # unavailable/ineligible, fail closed instead of silently routing
        # to an unrelated provider — even when other candidates exist.
        if any(
            rule.routing_strategy is RoutingStrategy.EXPLICIT for rule in rules
        ) and not any(
            candidate.strategy is RoutingStrategy.EXPLICIT
            for candidate in candidates
        ):
            raise NoEligibleProviderError(
                "Explicitly selected provider is unavailable for this model",
                code="explicit_provider_unavailable",
            )

        if not candidates:
            raise NoEligibleProviderError(
                "No eligible provider is configured for this model",
                code="no_eligible_provider",
            )

        return self._order(candidates)

    @staticmethod
    def _tiebreak(candidate: RouteCandidate) -> tuple:
        return (
            candidate.rule_priority,
            candidate.provider.priority,
            candidate.provider.provider_type,
            candidate.model.model_name,
        )

    def _order(self, candidates: list[RouteCandidate]) -> list[RouteCandidate]:
        strategies = {candidate.strategy for candidate in candidates}

        if RoutingStrategy.EXPLICIT in strategies:
            # A specific rule pins the provider: no silent substitution.
            explicit = [
                candidate
                for candidate in candidates
                if candidate.strategy is RoutingStrategy.EXPLICIT
            ]
            return sorted(explicit, key=self._tiebreak)

        if strategies == {RoutingStrategy.CHEAPEST}:
            return self._order_cheapest(candidates)

        return sorted(candidates, key=self._tiebreak)

    def _order_cheapest(
        self, candidates: list[RouteCandidate]
    ) -> list[RouteCandidate]:
        """Order by active versioned developer price (input + output per M).

        Candidates without an active `model_prices` row are excluded:
        price comparison must never select unknown/inactive pricing.
        Comparison happens within a single currency (chosen deterministically
        from the highest-priority priced candidate), never across currencies.
        Ties break deterministically on rule/provider priority, provider
        type, then model name.
        """
        priced = []
        for candidate in candidates:
            price = get_active_price(self._session, candidate.model.id)
            if price is not None:
                priced.append((price, candidate))
        if not priced:
            raise NoEligibleProviderError(
                "No provider with configured pricing is available for this model",
                code="pricing_not_configured",
            )
        priced.sort(key=lambda item: self._tiebreak(item[1]))
        currency = priced[0][0].currency
        same_currency = [item for item in priced if item[0].currency == currency]
        same_currency.sort(
            key=lambda item: (
                item[0].input_price_per_million + item[0].output_price_per_million,
                *self._tiebreak(item[1]),
            )
        )
        return [candidate for _price, candidate in same_currency]

    async def execute(
        self,
        *,
        tenant_id: uuid.UUID,
        requested_model: str,
        provider_request: ProviderRequest,
        required_capabilities: set[str] | None = None,
        max_attempts: int | None = None,
    ) -> RouteResult:
        candidates = self.resolve_candidates(
            tenant_id=tenant_id,
            requested_model=requested_model,
            required_capabilities=required_capabilities,
        )
        primary = candidates[0]
        allow_fallback = primary.strategy is RoutingStrategy.FALLBACK
        chain = candidates if allow_fallback else [primary]
        attempt_limit = max_attempts or settings.routing_max_attempts

        attempts: list[RouteAttempt] = []
        seen_providers: set[str] = set()
        last_error: ProviderError | None = None

        for candidate in chain:
            if len(attempts) >= attempt_limit:
                break

            provider_type = candidate.provider.provider_type
            if provider_type in seen_providers:
                continue
            seen_providers.add(provider_type)

            breaker = self._breakers.get(provider_type)
            if not breaker.allow_request():
                logger.info("Circuit breaker open for provider %s", provider_type)
                continue

            started = time.perf_counter()
            request = provider_request.model_copy(
                update={"model": candidate.model.model_name}
            )
            try:
                response = await candidate.adapter.generate(request)
            except ProviderError as exc:
                latency_ms = max(0, int((time.perf_counter() - started) * 1000))
                breaker.record_failure(latency_ms=latency_ms)
                attempts.append(
                    RouteAttempt(
                        provider=provider_type,
                        model=candidate.model.model_name,
                        success=False,
                        error_type=type(exc).__name__,
                        latency_ms=latency_ms,
                    )
                )
                last_error = exc

                if not allow_fallback or not is_retryable_provider_error(exc):
                    break
                if isinstance(exc, ProviderTimeoutError):
                    # Ambiguous: the provider may already have charged.
                    break
                continue

            latency_ms = max(0, int((time.perf_counter() - started) * 1000))
            breaker.record_success(latency_ms=latency_ms)
            attempts.append(
                RouteAttempt(
                    provider=provider_type,
                    model=candidate.model.model_name,
                    success=True,
                    latency_ms=latency_ms,
                )
            )
            return RouteResult(
                response=response,
                strategy=primary.strategy.value,
                attempts=tuple(attempts),
            )

        raise RoutingExecutionError(
            attempts=tuple(attempts), last_error=last_error
        )

    async def open_stream(
        self,
        *,
        tenant_id: uuid.UUID,
        requested_model: str,
        provider_request: ProviderRequest,
        required_capabilities: set[str] | None = None,
    ) -> RouteStream:
        """Resolve a provider and open an incremental stream.

        Streaming never falls back: once a paid stream may have started, a
        second attempt could double-charge. Unsupported capability is rejected
        before any upstream request.
        """
        candidates = self.resolve_candidates(
            tenant_id=tenant_id,
            requested_model=requested_model,
            required_capabilities=required_capabilities,
        )
        primary = candidates[0]

        if not primary.adapter.supports_streaming:
            raise StreamingNotSupportedError(
                f"Provider {primary.provider.provider_type} does not support streaming",
                code="provider_streaming_unsupported",
            )
        if (
            primary.model.capabilities is not None
            and not primary.model.supports_streaming
        ):
            raise StreamingNotSupportedError(
                "The requested model does not support streaming",
                code="model_streaming_unsupported",
            )

        breaker = self._breakers.get(primary.provider.provider_type)
        if not breaker.allow_request():
            raise NoEligibleProviderError(
                "Provider circuit breaker is open", code="circuit_open"
            )

        request = provider_request.model_copy(
            update={"model": primary.model.model_name, "stream": True}
        )
        events = self._track_stream(
            primary.adapter.generate_stream(request), breaker
        )
        return RouteStream(
            events=events,
            strategy=primary.strategy.value,
            provider=primary.provider.provider_type,
            model=primary.model.model_name,
        )

    async def _track_stream(
        self,
        events: AsyncIterator[ProviderStreamEvent],
        breaker,
    ) -> AsyncIterator[ProviderStreamEvent]:
        try:
            async for event in events:
                yield event
        except ProviderError:
            breaker.record_failure()
            raise
        else:
            breaker.record_success()
