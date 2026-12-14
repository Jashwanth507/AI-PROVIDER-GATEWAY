"""Routing engine and circuit breaker tests (no provider calls)."""

import threading
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models import Model, Provider, ProviderStatus, RoutingRule, Tenant
from app.models.enums import RoutingStrategy
from app.providers.base import (
    BaseProvider,
    ProviderChoice,
    ProviderKind,
    ProviderMessage,
    ProviderMessageOut,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
)
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderInvalidRequest,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.registry import ProviderRegistry
from app.routing.engine import (
    ModelNotAvailableError,
    NoEligibleProviderError,
    RoutingEngine,
    RoutingExecutionError,
)
from app.routing.health import CircuitBreaker, CircuitBreakerRegistry, CircuitState
from app.services.pricing import configure_model_price
from tests.factories import create_tenant

pytestmark = pytest.mark.anyio


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


class StubAdapter(BaseProvider):
    provider_kind = ProviderKind.LIVE
    supports_streaming = False

    def __init__(
        self,
        name: str,
        *,
        error: Exception | None = None,
        served_model: str | None = None,
        configured: bool = True,
    ) -> None:
        self.provider_name = name
        self._error = error
        self._served_model = served_model
        self._configured = configured
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return ProviderResponse(
            id=f"{self.provider_name}-id",
            model=self._served_model or request.model,
            choices=[
                ProviderChoice(
                    message=ProviderMessageOut(role="assistant", content="ok"),
                    finish_reason="stop",
                )
            ],
            usage=ProviderUsage(
                input_tokens=1, output_tokens=1, total_tokens=2
            ),
            provider=self.provider_name,
            upstream_request_id=f"{self.provider_name}-req",
            finish_reason="stop",
        )


def _request(model: str = "model-a") -> ProviderRequest:
    return ProviderRequest(
        model=model,
        messages=[ProviderMessage(role="user", content="hi")],
    )


def _add_provider(
    db_session: Session,
    tenant: Tenant,
    *,
    name: str,
    provider_type: str | None = None,
    priority: int = 10,
    model_name: str = "model-a",
    public_model_id: str | None = None,
    model_active: bool = True,
    provider_active: bool = True,
) -> tuple[Provider, Model]:
    provider = Provider(
        name=name,
        provider_type=provider_type or name,
        priority=priority,
        status=ProviderStatus.ACTIVE if provider_active else ProviderStatus.DISABLED,
    )
    db_session.add(provider)
    db_session.flush()
    model = Model(
        provider_id=provider.id,
        model_name=model_name,
        public_model_id=public_model_id,
        display_name=model_name,
        capabilities=["chat"],
        context_window=1000,
        is_active=model_active,
    )
    db_session.add(model)
    db_session.commit()
    return provider, model


def _engine(
    db_session: Session,
    registry: ProviderRegistry,
    *,
    failure_threshold: int = 2,
) -> RoutingEngine:
    return RoutingEngine(
        session=db_session,
        registry=registry,
        breakers=CircuitBreakerRegistry(
            failure_threshold=failure_threshold, recovery_timeout=10
        ),
    )


def _fallback_rule(
    db_session: Session,
    tenant: Tenant,
    model: Model,
    provider: Provider,
    priority: int,
    strategy: RoutingStrategy = RoutingStrategy.FALLBACK,
) -> None:
    db_session.add(
        RoutingRule(
            tenant_id=tenant.id,
            model_id=model.id,
            provider_id=provider.id,
            routing_strategy=strategy,
            priority=priority,
            is_active=True,
        )
    )
    db_session.commit()


async def test_specific_model_routing(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="p1")
    adapter = StubAdapter("p1")

    result = await _engine(db_session, ProviderRegistry([adapter])).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "p1"
    assert result.attempts[0].success is True
    assert adapter.calls == 1


async def test_unknown_model_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    engine = _engine(db_session, ProviderRegistry([StubAdapter("p1")]))

    with pytest.raises(ModelNotAvailableError) as exc:
        await engine.execute(
            tenant_id=tenant.id,
            requested_model="nope",
            provider_request=_request("nope"),
        )

    assert exc.value.code == "model_not_found"


async def test_disabled_model_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="p1", model_active=False)
    engine = _engine(db_session, ProviderRegistry([StubAdapter("p1")]))

    with pytest.raises(ModelNotAvailableError) as exc:
        await engine.execute(
            tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
        )

    assert exc.value.code == "model_disabled"


async def test_disabled_provider_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="p1", provider_active=False)
    engine = _engine(db_session, ProviderRegistry([StubAdapter("p1")]))

    with pytest.raises(NoEligibleProviderError):
        await engine.execute(
            tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
        )


async def test_priority_routing_selects_highest_priority(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="primary", priority=10)
    _add_provider(db_session, tenant, name="secondary", priority=20)
    primary = StubAdapter("primary")
    secondary = StubAdapter("secondary")

    result = await _engine(
        db_session, ProviderRegistry([primary, secondary])
    ).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "primary"
    assert primary.calls == 1
    assert secondary.calls == 0


async def test_capability_compatibility_filter(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="p1")
    engine = _engine(db_session, ProviderRegistry([StubAdapter("p1")]))

    with pytest.raises(NoEligibleProviderError):
        await engine.execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
            required_capabilities={"vision"},
        )


async def test_missing_provider_credentials_is_skipped(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="gemini", provider_type="gemini")
    engine = _engine(
        db_session,
        ProviderRegistry([StubAdapter("gemini", configured=False)]),
    )

    with pytest.raises(NoEligibleProviderError):
        await engine.execute(
            tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
        )


async def test_successful_fallback(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(
        db_session, tenant, name="provider-a", priority=10
    )
    provider_b, model_b = _add_provider(
        db_session, tenant, name="provider-b", priority=20
    )
    _fallback_rule(db_session, tenant, model_a, provider_a, 1)
    _fallback_rule(db_session, tenant, model_b, provider_b, 2)

    failing = StubAdapter(
        "provider-a",
        error=ProviderUnavailableError(
            "upstream down", code="upstream_server_error"
        ),
    )
    succeeding = StubAdapter("provider-b")

    result = await _engine(
        db_session, ProviderRegistry([failing, succeeding])
    ).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "provider-b"
    assert result.strategy == "fallback"
    assert [attempt.success for attempt in result.attempts] == [False, True]
    assert failing.calls == 1
    assert succeeding.calls == 1


async def test_no_fallback_for_authentication_error(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    provider_b, model_b = _add_provider(db_session, tenant, name="provider-b")
    _fallback_rule(db_session, tenant, model_a, provider_a, 1)
    _fallback_rule(db_session, tenant, model_b, provider_b, 2)

    failing = StubAdapter(
        "provider-a", error=ProviderAuthenticationError("bad key")
    )
    other = StubAdapter("provider-b")

    with pytest.raises(RoutingExecutionError) as exc:
        await _engine(db_session, ProviderRegistry([failing, other])).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert len(exc.value.attempts) == 1
    assert other.calls == 0


async def test_no_fallback_for_invalid_request(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    provider_b, model_b = _add_provider(db_session, tenant, name="provider-b")
    _fallback_rule(db_session, tenant, model_a, provider_a, 1)
    _fallback_rule(db_session, tenant, model_b, provider_b, 2)

    failing = StubAdapter(
        "provider-a", error=ProviderInvalidRequest("bad request")
    )
    other = StubAdapter("provider-b")

    with pytest.raises(RoutingExecutionError):
        await _engine(db_session, ProviderRegistry([failing, other])).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert other.calls == 0


async def test_no_infinite_fallback(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    provider_b, model_b = _add_provider(db_session, tenant, name="provider-b")
    _fallback_rule(db_session, tenant, model_a, provider_a, 1)
    _fallback_rule(db_session, tenant, model_b, provider_b, 2)

    error = ProviderUnavailableError("down", code="upstream_server_error")
    first = StubAdapter("provider-a", error=error)
    second = StubAdapter("provider-b", error=error)

    with pytest.raises(RoutingExecutionError) as exc:
        await _engine(db_session, ProviderRegistry([first, second])).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert len(exc.value.attempts) == 2
    assert first.calls == 1
    assert second.calls == 1


async def test_no_duplicate_provider_attempt(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider, model = _add_provider(db_session, tenant, name="p1")
    second_model = Model(
        provider_id=provider.id,
        model_name="model-a-v2",
        public_model_id="model-a",
        display_name="alias",
        is_active=True,
    )
    db_session.add(second_model)
    db_session.commit()
    _fallback_rule(db_session, tenant, model, provider, 1)
    _fallback_rule(db_session, tenant, second_model, provider, 2)

    adapter = StubAdapter("p1")

    result = await _engine(db_session, ProviderRegistry([adapter])).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert len(result.attempts) == 1
    assert adapter.calls == 1


async def test_timeout_is_not_retried(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    provider_b, model_b = _add_provider(db_session, tenant, name="provider-b")
    _fallback_rule(db_session, tenant, model_a, provider_a, 1)
    _fallback_rule(db_session, tenant, model_b, provider_b, 2)

    timing_out = StubAdapter(
        "provider-a", error=ProviderTimeoutError("timed out")
    )
    other = StubAdapter("provider-b")

    with pytest.raises(RoutingExecutionError) as exc:
        await _engine(db_session, ProviderRegistry([timing_out, other])).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert len(exc.value.attempts) == 1
    assert other.calls == 0


def test_circuit_breaker_opens() -> None:
    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout=10)

    assert breaker.allow_request(now=0) is True
    breaker.record_failure(now=0)
    assert breaker.state is CircuitState.CLOSED
    assert breaker.allow_request(now=1) is True
    breaker.record_failure(now=1)

    assert breaker.state is CircuitState.OPEN
    assert breaker.allow_request(now=2) is False


def test_circuit_breaker_recovers_through_half_open() -> None:
    breaker = CircuitBreaker(failure_threshold=1, recovery_timeout=10)
    breaker.record_failure(now=0)
    assert breaker.state is CircuitState.OPEN

    assert breaker.allow_request(now=10) is True
    assert breaker.state is CircuitState.HALF_OPEN

    breaker.record_success(now=11)
    assert breaker.state is CircuitState.CLOSED
    assert breaker.consecutive_failures == 0


def _price(
    db_session: Session, model: Model, *, input_price: str, output_price: str
) -> None:
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal(input_price),
        output_price_per_million=Decimal(output_price),
    )
    db_session.commit()


async def test_cheapest_uses_versioned_prices_and_excludes_unpriced(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(
        db_session, tenant, name="provider-a", priority=10
    )
    provider_b, model_b = _add_provider(
        db_session, tenant, name="provider-b", priority=20
    )
    provider_c, model_c = _add_provider(
        db_session, tenant, name="provider-c", priority=1
    )
    # Legacy catalogue columns say the opposite of the versioned prices;
    # cheapest routing must use the versioned developer prices.
    model_a.input_price = Decimal("1")
    model_a.output_price = Decimal("1")
    model_b.input_price = Decimal("999")
    model_b.output_price = Decimal("999")
    db_session.commit()
    _price(db_session, model_a, input_price="100", output_price="100")
    _price(db_session, model_b, input_price="1", output_price="1")
    # provider-c intentionally has no configured price at all.
    for model, provider, priority in (
        (model_a, provider_a, 30),
        (model_b, provider_b, 20),
        (model_c, provider_c, 10),
    ):
        _fallback_rule(
            db_session, tenant, model, provider, priority,
            strategy=RoutingStrategy.CHEAPEST,
        )

    adapter_a, adapter_b, adapter_c = (
        StubAdapter("provider-a"),
        StubAdapter("provider-b"),
        StubAdapter("provider-c"),
    )
    result = await _engine(
        db_session, ProviderRegistry([adapter_a, adapter_b, adapter_c])
    ).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "provider-b"
    assert adapter_a.calls == 0
    assert adapter_c.calls == 0  # unpriced: never selected for price comparison


async def test_cheapest_without_any_pricing_is_rejected(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    _fallback_rule(
        db_session, tenant, model_a, provider_a, 1,
        strategy=RoutingStrategy.CHEAPEST,
    )

    with pytest.raises(NoEligibleProviderError) as exc:
        await _engine(
            db_session, ProviderRegistry([StubAdapter("provider-a")])
        ).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert exc.value.code == "pricing_not_configured"


async def test_cheapest_tie_breaks_deterministically(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    provider_z, model_z = _add_provider(
        db_session, tenant, name="zeta", priority=10
    )
    provider_a, model_a = _add_provider(
        db_session, tenant, name="alpha", priority=10
    )
    _price(db_session, model_z, input_price="10", output_price="20")
    _price(db_session, model_a, input_price="10", output_price="20")
    _fallback_rule(
        db_session, tenant, model_z, provider_z, 1,
        strategy=RoutingStrategy.CHEAPEST,
    )
    _fallback_rule(
        db_session, tenant, model_a, provider_a, 1,
        strategy=RoutingStrategy.CHEAPEST,
    )

    result = await _engine(
        db_session,
        ProviderRegistry([StubAdapter("zeta"), StubAdapter("alpha")]),
    ).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "alpha"


async def test_explicit_provider_is_pinned_despite_priority(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(
        db_session, tenant, name="provider-a", priority=1
    )
    provider_b, model_b = _add_provider(
        db_session, tenant, name="provider-b", priority=99
    )
    _fallback_rule(
        db_session, tenant, model_b, provider_b, 1,
        strategy=RoutingStrategy.EXPLICIT,
    )

    adapter_a, adapter_b = StubAdapter("provider-a"), StubAdapter("provider-b")
    result = await _engine(
        db_session, ProviderRegistry([adapter_a, adapter_b])
    ).execute(
        tenant_id=tenant.id, requested_model="model-a", provider_request=_request()
    )

    assert result.response.provider == "provider-b"
    assert result.strategy == "explicit"
    assert adapter_a.calls == 0


async def test_explicit_unavailable_provider_fails_closed(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(
        db_session, tenant, name="provider-a", priority=1
    )
    provider_b, model_b = _add_provider(
        db_session, tenant, name="provider-b", provider_active=False
    )
    _fallback_rule(
        db_session, tenant, model_b, provider_b, 1,
        strategy=RoutingStrategy.EXPLICIT,
    )

    adapter_a = StubAdapter("provider-a")
    with pytest.raises(NoEligibleProviderError) as exc:
        await _engine(
            db_session,
            ProviderRegistry([adapter_a, StubAdapter("provider-b")]),
        ).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert exc.value.code == "explicit_provider_unavailable"
    assert adapter_a.calls == 0  # never silently substitutes another provider


async def test_explicit_unconfigured_provider_fails_closed(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    provider_a, model_a = _add_provider(db_session, tenant, name="provider-a")
    provider_b, model_b = _add_provider(db_session, tenant, name="provider-b")
    _fallback_rule(
        db_session, tenant, model_b, provider_b, 1,
        strategy=RoutingStrategy.EXPLICIT,
    )

    adapter_a = StubAdapter("provider-a")
    with pytest.raises(NoEligibleProviderError) as exc:
        await _engine(
            db_session,
            ProviderRegistry(
                [adapter_a, StubAdapter("provider-b", configured=False)]
            ),
        ).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert exc.value.code == "explicit_provider_unavailable"
    assert adapter_a.calls == 0


async def test_no_fallback_when_not_enabled(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    _add_provider(db_session, tenant, name="provider-a", priority=10)
    _add_provider(db_session, tenant, name="provider-b", priority=20)

    failing = StubAdapter(
        "provider-a",
        error=ProviderUnavailableError("down", code="upstream_server_error"),
    )
    other = StubAdapter("provider-b")

    with pytest.raises(RoutingExecutionError) as exc:
        await _engine(db_session, ProviderRegistry([failing, other])).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
        )

    assert len(exc.value.attempts) == 1
    assert other.calls == 0


async def test_fallback_attempt_limit_is_bounded(db_session: Session) -> None:
    tenant = create_tenant(db_session)
    providers = [
        _add_provider(db_session, tenant, name=f"provider-{letter}", priority=p)
        for letter, p in (("a", 10), ("b", 20), ("c", 30))
    ]
    for (provider, model), priority in zip(providers, (1, 2, 3)):
        _fallback_rule(db_session, tenant, model, provider, priority)

    error = ProviderUnavailableError("down", code="upstream_server_error")
    adapters = [StubAdapter(f"provider-{letter}", error=error) for letter in "abc"]

    with pytest.raises(RoutingExecutionError) as exc:
        await _engine(db_session, ProviderRegistry(adapters)).execute(
            tenant_id=tenant.id,
            requested_model="model-a",
            provider_request=_request(),
            max_attempts=2,
        )

    assert len(exc.value.attempts) == 2
    assert adapters[2].calls == 0


async def test_routing_rules_are_tenant_scoped(db_session: Session) -> None:
    tenant_a = create_tenant(db_session)
    tenant_b = create_tenant(db_session)
    _add_provider(db_session, tenant_a, name="provider-a", priority=1)
    provider_b, model_b = _add_provider(
        db_session, tenant_a, name="provider-b", priority=99
    )
    _fallback_rule(
        db_session, tenant_a, model_b, provider_b, 1,
        strategy=RoutingStrategy.EXPLICIT,
    )

    registry = ProviderRegistry([StubAdapter("provider-a"), StubAdapter("provider-b")])
    engine = _engine(db_session, registry)

    pinned = await engine.execute(
        tenant_id=tenant_a.id,
        requested_model="model-a",
        provider_request=_request(),
    )
    assert pinned.response.provider == "provider-b"

    unpinned = await engine.execute(
        tenant_id=tenant_b.id,
        requested_model="model-a",
        provider_request=_request(),
    )
    assert unpinned.response.provider == "provider-a"


def test_circuit_breaker_concurrent_failures_counted_exactly() -> None:
    breaker = CircuitBreaker(failure_threshold=100, recovery_timeout=10)
    barrier = threading.Barrier(20)

    def worker() -> None:
        barrier.wait(timeout=10)
        breaker.record_failure(now=0)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert breaker.consecutive_failures == 20
    assert breaker.state is CircuitState.CLOSED


def test_circuit_breaker_half_open_allows_single_concurrent_probe() -> None:
    breaker = CircuitBreaker(
        failure_threshold=1, recovery_timeout=10, half_open_max_calls=1
    )
    breaker.record_failure(now=0)
    assert breaker.state is CircuitState.OPEN

    barrier = threading.Barrier(10)
    results: list[bool] = []

    def worker() -> None:
        barrier.wait(timeout=10)
        results.append(breaker.allow_request(now=10))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert results.count(True) == 1
    assert breaker.state is CircuitState.HALF_OPEN
