"""Unified chat-completion orchestration through the routing engine.

Flow: validated public request -> RoutingEngine (catalogue + registry +
circuit breaker) -> selected adapter -> normalized provider response -> short
database transaction for request/usage records. The database transaction is
never held while waiting for a provider.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from decimal import ROUND_HALF_UP, Decimal
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.context import ApiKeyContext
from app.core.config import settings
from app.core.errors import GatewayError
from app.core import log_context
from app.core.sse import format_sse_comment, format_sse_data
from app.db.session import get_session_factory
from app.models import ApiRequest, UsageRecord
from app.providers.base import (
    ProviderRequest,
    ProviderStreamEvent,
    ProviderUsage,
    StreamEventType,
)
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderError,
    ProviderInvalidRequest,
    ProviderModelNotFound,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.routing.engine import (
    ModelNotAvailableError,
    NoEligibleProviderError,
    RouteStream,
    RoutingEngine,
    RoutingError,
    StreamingNotSupportedError,
)
from app.schemas.chat import (
    ChatChoice,
    ChatChoiceMessage,
    ChatCompletionAPIRequest,
    ChatCompletionAPIResponse,
    ChatUsageOut,
)
from app.services import wallet as wallet_service
from app.services.pricing import (
    calculate_developer_charge,
    calculate_provider_cost,
    calculate_reservation,
    calculate_token_cost,
    estimate_input_tokens,
    get_active_price,
)
from app.services.wallet import (
    InsufficientBalance,
    SettlementExceedsReservation,
    SpendCapExceeded,
    WalletError,
    WalletInactive,
    WalletNotFound,
    spend_period_bounds,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GatewayChatOutcome:
    response: ChatCompletionAPIResponse
    upstream_request_id: str | None
    usage_recorded: bool
    spend_warning: str | None = None


@dataclass(frozen=True)
class StreamBilling:
    tenant_id: uuid.UUID
    api_key_id: uuid.UUID
    reservation_id: uuid.UUID
    model_id: uuid.UUID
    provider_id: uuid.UUID
    input_price_per_million: Decimal
    output_price_per_million: Decimal
    pricing_version: int
    currency: str
    # Snapshot of upstream cost rates from the same price version; None
    # means provider cost is unknown (never treated as zero).
    provider_input_price_per_million: Decimal | None = None
    provider_output_price_per_million: Decimal | None = None


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _message_texts(messages) -> list[str]:
    texts: list[str] = []
    for message in messages:
        if isinstance(message.content, str):
            texts.append(message.content)
        else:
            texts.extend(part.text or "" for part in message.content)
    return texts


def map_provider_error(exc: ProviderError) -> GatewayError:
    """Translate a provider failure into a client-safe gateway error.

    Upstream credential problems are server/configuration failures (5xx), not
    the developer's 401.
    """
    common = {"upstream_request_id": exc.upstream_request_id}

    if isinstance(exc, ProviderNotConfigured):
        return GatewayError(
            503,
            "The upstream AI provider is not configured",
            error_type="server_error",
            code=exc.code or "upstream_not_configured",
            **common,
        )
    if isinstance(exc, ProviderAuthenticationError):
        return GatewayError(
            502,
            "The upstream AI provider rejected the server credentials",
            error_type="upstream_error",
            code=exc.code or "upstream_authentication_error",
            **common,
        )
    if isinstance(exc, ProviderRateLimitError):
        headers = {"Retry-After": exc.retry_after} if exc.retry_after else None
        return GatewayError(
            503,
            "The upstream AI provider is rate limited; retry later",
            error_type="server_error",
            code=exc.code or "upstream_rate_limit",
            headers=headers,
            **common,
        )
    if isinstance(exc, ProviderTimeoutError):
        return GatewayError(
            504,
            "The upstream AI provider timed out",
            error_type="server_error",
            code=exc.code or "upstream_timeout",
            **common,
        )
    if isinstance(exc, ProviderModelNotFound):
        return GatewayError(
            400,
            "The requested model is not available",
            code=exc.code or "model_not_found",
            param="model",
            **common,
        )
    if isinstance(exc, ProviderInvalidRequest):
        return GatewayError(
            400,
            "The upstream AI provider rejected the request",
            code=exc.code or "upstream_invalid_request",
            **common,
        )
    if isinstance(exc, ProviderUnavailableError):
        return GatewayError(
            502,
            "The upstream AI provider is unavailable",
            error_type="upstream_error",
            code=exc.code or "upstream_unavailable",
            **common,
        )
    if isinstance(exc, ProviderResponseError):
        return GatewayError(
            502,
            "The upstream AI provider returned an invalid response",
            error_type="upstream_error",
            code=exc.code or "upstream_invalid_response",
            **common,
        )

    return GatewayError(
        502,
        "The upstream AI provider request failed",
        error_type="upstream_error",
        code=exc.code or "upstream_error",
        **common,
    )


def _map_routing_error(exc: RoutingError) -> GatewayError:
    last_error = getattr(exc, "last_error", None)
    if last_error is not None:
        return map_provider_error(last_error)
    if isinstance(exc, ModelNotAvailableError):
        return GatewayError(400, str(exc), code=exc.code, param="model")
    if isinstance(exc, StreamingNotSupportedError):
        return GatewayError(400, str(exc), code=exc.code, param="stream")
    if isinstance(exc, NoEligibleProviderError):
        return GatewayError(
            503, str(exc), error_type="server_error", code=exc.code
        )
    return GatewayError(
        503,
        "No AI provider could serve the request",
        error_type="server_error",
        code=exc.code,
    )


def _resolve_failed_billing(
    db: Session,
    *,
    tenant_id,
    gateway_request_id: str,
    exc: RoutingError,
) -> str:
    """Release only when the provider certainly did not produce a billable reply."""
    last_error = getattr(exc, "last_error", None)
    ambiguous = isinstance(last_error, ProviderTimeoutError) or (
        last_error is None
        and not isinstance(
            exc,
            (
                ModelNotAvailableError,
                NoEligibleProviderError,
                StreamingNotSupportedError,
            ),
        )
    )
    if ambiguous:
        return "reconciliation_required"

    try:
        wallet_service.release(
            db,
            tenant_id=tenant_id,
            gateway_request_id=gateway_request_id,
            reason=f"Provider failure: {type(last_error or exc).__name__}",
        )
    except WalletError:
        logger.exception("Failed to release reservation")
        return "reconciliation_required"
    return "released"


def _raise_routing_failure(
    db: Session,
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    requested_model: str,
    exc: RoutingError,
    started: float,
    reservation=None,
) -> None:
    last_error = getattr(exc, "last_error", None)
    attempts = getattr(exc, "attempts", ())
    error = _map_routing_error(exc)

    billing_status = None
    if reservation is not None:
        billing_status = _resolve_failed_billing(
            db,
            tenant_id=context.tenant_id,
            gateway_request_id=gateway_request_id,
            exc=exc,
        )

    logger.warning(
        "Routing failed: %s (model=%s)", type(exc).__name__, requested_model
    )
    _record_failed_request(
        db,
        context=context,
        gateway_request_id=gateway_request_id,
        requested_model=requested_model,
        provider_name=attempts[-1].provider if attempts else None,
        upstream_request_id=getattr(last_error, "upstream_request_id", None),
        status_code=error.status_code,
        latency_ms=_elapsed_ms(started),
        error_type=type(last_error or exc).__name__,
        routing_metadata={
            "strategy": None,
            "attempts": [attempt.as_dict() for attempt in attempts],
        },
        billing_status=billing_status,
        reservation_id=reservation.id if reservation is not None else None,
    )
    raise error from exc


def _payload_capabilities(payload) -> set[str]:
    """Capabilities a request needs, inferred from its actual content."""
    caps: set[str] = set()
    if getattr(payload, "tools", None):
        caps.add("tools")
    for message in payload.messages:
        if isinstance(message.content, list):
            for part in message.content:
                if getattr(part, "image_url", None):
                    caps.add("vision")
    return caps


def _capability_rejection(
    db: Session,
    *,
    context,
    gateway_request_id: str,
    requested_model: str,
    provider_name: str | None,
    param: str,
    started: float,
) -> GatewayError:
    """Record + build a 400 capability_not_supported error (pre-reservation)."""
    error = GatewayError(
        400,
        "Requested capability is not supported by this model",
        code="capability_not_supported",
        param=param,
    )
    _record_failed_request(
        db,
        context=context,
        gateway_request_id=gateway_request_id,
        requested_model=requested_model,
        provider_name=provider_name,
        upstream_request_id=None,
        status_code=error.status_code,
        latency_ms=_elapsed_ms(started),
        error_type="CapabilityNotSupported",
    )
    return error


def _pricing_currency_error(db: Session, tenant_id, price) -> GatewayError | None:
    """Fail closed when the price currency differs from the wallet currency.

    Charging amounts in one currency against a wallet denominated in
    another would silently misprice the request. A missing wallet is left
    to the existing wallet_not_found reservation path below.
    """
    try:
        wallet = wallet_service.get_wallet(db, tenant_id)
    except WalletNotFound:
        return None
    if wallet.currency != price.currency:
        return GatewayError(
            503,
            "Pricing currency does not match the wallet currency",
            error_type="server_error",
            code="pricing_currency_mismatch",
        )
    return None


def _capped_max_tokens(requested: int | None) -> int:
    """Enforce the configurable max_completion_tokens cap (credit protection)."""
    value = requested or settings.default_max_completion_tokens
    cap = max(1, settings.max_completion_tokens_cap)
    if value > cap:
        raise GatewayError(
            400,
            f"max_completion_tokens exceeds the configured cap of {cap}",
            error_type="invalid_request_error",
            code="invalid_request",
            param="max_completion_tokens",
        )
    return value


async def handle_chat_completion(
    *,
    db: Session,
    context: ApiKeyContext,
    payload: ChatCompletionAPIRequest,
    routing_engine: RoutingEngine,
    idempotency_key: str,
    gateway_request_id: str,
) -> GatewayChatOutcome:
    started = time.perf_counter()
    max_output_tokens = _capped_max_tokens(payload.max_completion_tokens)

    provider_request = ProviderRequest(
        model=payload.model,
        messages=payload.messages,
        temperature=payload.temperature,
        max_completion_tokens=max_output_tokens,
        stream=False,
        idempotency_key=idempotency_key,
    )

    try:
        candidates = routing_engine.resolve_candidates(
            tenant_id=context.tenant_id, requested_model=payload.model
        )
    except RoutingError as exc:
        _raise_routing_failure(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            exc=exc,
            started=started,
        )

    primary = candidates[0]
    log_context.tenant_id_var.set(str(context.tenant_id))
    log_context.provider_var.set(primary.provider.provider_type)
    log_context.model_var.set(payload.model)
    _caps = _payload_capabilities(payload)
    if "tools" in _caps:
        raise _capability_rejection(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            param="tools",
            started=started,
        )
    if "vision" in _caps and "vision" not in (primary.model.capabilities or []):
        raise _capability_rejection(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            param="model",
            started=started,
        )
    price = get_active_price(db, primary.model.id)
    if price is None:
        error = GatewayError(
            503,
            "Pricing is not configured for this model",
            error_type="server_error",
            code="pricing_not_configured",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="PriceNotConfigured",
        )
        raise error

    currency_error = _pricing_currency_error(db, context.tenant_id, price)
    if currency_error is not None:
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=currency_error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="PricingCurrencyMismatch",
            currency=price.currency,
            pricing_version=price.version,
        )
        raise currency_error

    estimated_input_tokens = estimate_input_tokens(
        _message_texts(payload.messages)
    )
    reservation_amount = calculate_reservation(
        price,
        estimated_input_tokens=estimated_input_tokens,
        max_output_tokens=max_output_tokens,
    )

    try:
        reservation = wallet_service.reserve(
            db,
            tenant_id=context.tenant_id,
            amount=reservation_amount,
            gateway_request_id=gateway_request_id,
            api_key_id=context.api_key_id,
            daily_spend_cap=context.daily_spend_cap,
            monthly_spend_cap=context.monthly_spend_cap,
            tenant_monthly_spend_cap=context.tenant_monthly_spend_cap,
        )
    except InsufficientBalance as exc:
        error = GatewayError(
            402,
            "Insufficient wallet balance for this request",
            code="insufficient_balance",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="InsufficientBalance",
        )
        raise error from exc
    except WalletNotFound as exc:
        error = GatewayError(
            402,
            "No wallet is configured for this tenant",
            code="wallet_not_found",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="WalletNotFound",
        )
        raise error from exc
    except WalletInactive as exc:
        error = GatewayError(
            403,
            "Wallet is not active",
            code="wallet_inactive",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="WalletInactive",
        )
        raise error from exc
    except SpendCapExceeded as exc:
        error = GatewayError(
            402,
            "Spend limit reached for this request",
            error_type="billing_error",
            code="spend_limit_reached",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="SpendCapExceeded",
            currency=price.currency,
            pricing_version=price.version,
        )
        try:
            from app.services import webhooks as _webhooks

            _day_start, _month_start, _day_label, _month_label = (
                spend_period_bounds()
            )
            _period = _day_label if exc.cap_kind == "daily" else _month_label
            _webhooks.deliver_event(
                db,
                tenant_id=context.tenant_id,
                event_type="spend_cap.reached",
                data={
                    "cap_kind": exc.cap_kind,
                    "api_key_id": str(context.api_key_id),
                    "request_id": gateway_request_id,
                },
                dedup_key=(
                    f"spend-cap:{exc.cap_kind}:{context.api_key_id}:{_period}"
                ),
            )
        except Exception:
            logger.debug("Spend-cap webhook delivery failed", exc_info=True)
        raise error from exc

    # Reservation-aware warning: pending holds (incl. this one) count.
    spend_warning = wallet_service.spend_warning_header(
        db,
        tenant_id=context.tenant_id,
        api_key_id=context.api_key_id,
        daily_spend_cap=context.daily_spend_cap,
        monthly_spend_cap=context.monthly_spend_cap,
        tenant_monthly_spend_cap=context.tenant_monthly_spend_cap,
    )

    try:
        route_result = await routing_engine.execute(
            tenant_id=context.tenant_id,
            requested_model=payload.model,
            provider_request=provider_request,
        )
    except RoutingError as exc:
        _raise_routing_failure(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            exc=exc,
            started=started,
            reservation=reservation,
        )

    latency_ms = _elapsed_ms(started)
    provider_response = route_result.response

    if provider_response.model != payload.model:
        # Preserve the served value; only log the discrepancy (no prompt data).
        logger.warning(
            "Provider served a different model: requested=%s served=%s",
            payload.model,
            provider_response.model,
        )

    choice = provider_response.choices[0]
    usage = provider_response.usage

    billing_status = "reconciliation_required"
    settlement = None
    developer_charge = None
    input_cost = output_cost = total_cost = None
    provider_input_cost = provider_output_cost = provider_total_cost = None

    if usage is not None:
        input_cost, output_cost, total_cost = calculate_developer_charge(
            price,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )
        (
            provider_input_cost,
            provider_output_cost,
            provider_total_cost,
        ) = calculate_provider_cost(
            price,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )

    response = ChatCompletionAPIResponse(
        id=provider_response.id,
        created=provider_response.created
        if provider_response.created is not None
        else int(time.time()),
        model=provider_response.model,
        choices=[
            ChatChoice(
                index=choice.index,
                message=ChatChoiceMessage(content=choice.message.content),
                finish_reason=choice.finish_reason
                or provider_response.finish_reason,
            )
        ],
        usage=(
            ChatUsageOut(
                prompt_tokens=usage.input_tokens,
                completion_tokens=usage.output_tokens,
                total_tokens=usage.total_tokens,
            )
            if usage is not None
            else None
        ),
    )

    reservation_id = reservation.id
    usage_recorded = False
    if usage is not None:
        # Trusted upstream usage is persisted BEFORE settlement (own
        # transaction): reconciliation always has real token data even when
        # settlement fails below.
        try:
            _record_usage_row(
                db,
                context=context,
                gateway_request_id=gateway_request_id,
                served_model=provider_response.model,
                provider_name=provider_response.provider,
                upstream_request_id=provider_response.upstream_request_id,
                usage=usage,
                input_cost=input_cost,
                output_cost=output_cost,
                total_cost=total_cost,
                provider_input_cost=provider_input_cost,
                provider_output_cost=provider_output_cost,
                provider_total_cost=provider_total_cost,
                currency=price.currency,
                pricing_version=price.version,
            )
            usage_recorded = True
        except SQLAlchemyError:
            # Non-fatal: the transactional write below retries and, if it
            # still fails, the request is parked without a settlement.
            db.rollback()
            logger.exception(
                "Could not persist usage before settlement for %s",
                gateway_request_id,
            )

    try:
        if usage is not None:
            # Pending wallet/ledger changes; committed with the rows below.
            settlement = wallet_service.settle(
                db,
                tenant_id=context.tenant_id,
                gateway_request_id=gateway_request_id,
                charge=total_cost,
                pricing_version=price.version,
                commit=False,
            )
            billing_status = "settled"
            developer_charge = total_cost
        recorded = _record_successful_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            served_model=provider_response.model,
            provider_name=provider_response.provider,
            upstream_request_id=provider_response.upstream_request_id,
            usage=None if usage_recorded else usage,
            latency_ms=latency_ms,
            routing_metadata=route_result.metadata(),
            billing_status=billing_status,
            reservation_id=reservation_id,
            settlement_id=(
                settlement.settlement_transaction_id if settlement else None
            ),
            developer_charge=developer_charge,
            currency=price.currency,
            pricing_version=price.version,
            input_cost=input_cost,
            output_cost=output_cost,
            total_cost=total_cost,
            provider_input_cost=provider_input_cost,
            provider_output_cost=provider_output_cost,
            provider_total_cost=provider_total_cost,
        )
        usage_recorded = usage_recorded or recorded
    except SettlementExceedsReservation as exc:
        db.rollback()
        shortfall = getattr(exc, "shortfall", None)
        logger.error(
            "Settlement shortfall for %s: reserved=%s charge=%s shortfall=%s",
            gateway_request_id,
            getattr(exc, "reserved", None),
            getattr(exc, "charge", None),
            shortfall,
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=provider_response.provider,
            upstream_request_id=provider_response.upstream_request_id,
            status_code=502,
            latency_ms=latency_ms,
            error_type="SettlementShortfall",
            routing_metadata={
                **(route_result.metadata() or {}),
                "settlement_shortfall": str(shortfall),
                "usage_recorded": usage_recorded,
            },
            billing_status="reconciliation_required",
            reservation_id=reservation_id,
            served_model=provider_response.model,
            currency=price.currency,
            pricing_version=price.version,
        )
    except (WalletError, SQLAlchemyError):
        # Wallet + request/usage writes share one transaction: roll back all.
        db.rollback()
        logger.exception(
            "Atomic settlement/recording failed for %s", gateway_request_id
        )
        usage_recorded = False
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=provider_response.provider,
            upstream_request_id=provider_response.upstream_request_id,
            status_code=502,
            latency_ms=latency_ms,
            error_type="SettlementRecordingFailed",
            billing_status="reconciliation_required",
            reservation_id=reservation_id,
            served_model=provider_response.model,
            currency=price.currency,
            pricing_version=price.version,
        )

    return GatewayChatOutcome(
        response=response,
        upstream_request_id=provider_response.upstream_request_id,
        usage_recorded=usage_recorded,
        spend_warning=spend_warning,
    )


def _base_request_row(
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    requested_model: str,
    served_model: str | None,
    provider_name: str | None,
    upstream_request_id: str | None,
    status_code: int,
    latency_ms: int,
    error_type: str | None,
    routing_metadata: dict[str, Any] | None = None,
    stream_status: str | None = None,
    usage_complete: bool | None = None,
    billing_status: str | None = None,
    reservation_id=None,
    settlement_id=None,
    developer_charge=None,
    currency: str | None = None,
    pricing_version: int | None = None,
) -> ApiRequest:
    return ApiRequest(
        tenant_id=context.tenant_id,
        api_key_id=context.api_key_id,
        user_id=context.user_id,
        request_id=gateway_request_id,
        upstream_request_id=upstream_request_id,
        requested_model=requested_model,
        served_model=served_model,
        model_name=served_model or requested_model,
        provider_name=provider_name,
        status_code=status_code,
        latency_ms=latency_ms,
        error_type=error_type,
        routing_metadata=routing_metadata,
        stream_status=stream_status,
        usage_complete=usage_complete,
        billing_status=billing_status,
        reservation_id=reservation_id,
        settlement_id=settlement_id,
        developer_charge=developer_charge,
        currency=currency,
        pricing_version=pricing_version,
    )


def _record_usage_row(
    db: Session,
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    served_model: str | None,
    provider_name: str | None,
    upstream_request_id: str | None,
    usage: Any,
    input_cost: Any,
    output_cost: Any,
    total_cost: Any,
    provider_input_cost: Any,
    provider_output_cost: Any,
    provider_total_cost: Any,
    currency: str | None,
    pricing_version: int | None,
) -> None:
    """Commit the trusted upstream usage row on its own, before settlement."""
    db.add(
        UsageRecord(
            tenant_id=context.tenant_id,
            api_key_id=context.api_key_id,
            provider_name=provider_name,
            model_name=served_model,
            request_id=gateway_request_id,
            upstream_request_id=upstream_request_id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            total_cost=total_cost,
            provider_input_cost=provider_input_cost,
            provider_output_cost=provider_output_cost,
            provider_total_cost=provider_total_cost,
            currency=currency,
            pricing_version=pricing_version,
        )
    )
    db.commit()


def _record_failed_request(
    db: Session,
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    requested_model: str,
    provider_name: str | None,
    upstream_request_id: str | None,
    status_code: int,
    latency_ms: int,
    error_type: str,
    routing_metadata: dict[str, Any] | None = None,
    billing_status: str | None = None,
    reservation_id=None,
    served_model: str | None = None,
    currency: str | None = None,
    pricing_version: int | None = None,
) -> None:
    try:
        db.add(
            _base_request_row(
                context=context,
                gateway_request_id=gateway_request_id,
                requested_model=requested_model,
                served_model=served_model,
                provider_name=provider_name,
                upstream_request_id=upstream_request_id,
                status_code=status_code,
                latency_ms=latency_ms,
                error_type=error_type,
                routing_metadata=routing_metadata,
                billing_status=billing_status,
                reservation_id=reservation_id,
                currency=currency,
                pricing_version=pricing_version,
            )
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Failed to persist failed request record")


def _record_successful_request(
    db: Session,
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    requested_model: str,
    served_model: str,
    provider_name: str,
    upstream_request_id: str | None,
    usage: ProviderUsage | None,
    latency_ms: int,
    routing_metadata: dict[str, Any] | None = None,
    billing_status: str | None = None,
    reservation_id=None,
    settlement_id=None,
    developer_charge=None,
    currency: str | None = None,
    pricing_version: int | None = None,
    input_cost=None,
    output_cost=None,
    total_cost=None,
    provider_input_cost=None,
    provider_output_cost=None,
    provider_total_cost=None,
) -> bool:
    """Persist the request log and (when reported) usage in one short transaction."""
    try:
        db.add(
            _base_request_row(
                context=context,
                gateway_request_id=gateway_request_id,
                requested_model=requested_model,
                served_model=served_model,
                provider_name=provider_name,
                upstream_request_id=upstream_request_id,
                status_code=200,
                latency_ms=latency_ms,
                error_type=None,
                routing_metadata=routing_metadata,
                billing_status=billing_status,
                reservation_id=reservation_id,
                settlement_id=settlement_id,
                developer_charge=developer_charge,
                currency=currency,
                pricing_version=pricing_version,
            )
        )

        if usage is not None:
            db.add(
                UsageRecord(
                    tenant_id=context.tenant_id,
                    api_key_id=context.api_key_id,
                    # The local catalogue has no authoritative priced row for
                    # this model yet; NULL is "not priced", never a zero charge.
                    provider_id=None,
                    model_id=None,
                    provider_name=provider_name,
                    model_name=served_model,
                    request_id=gateway_request_id,
                    upstream_request_id=upstream_request_id,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.total_tokens,
                    input_cost=input_cost,
                    output_cost=output_cost,
                    total_cost=total_cost,
                    provider_input_cost=provider_input_cost,
                    provider_output_cost=provider_output_cost,
                    provider_total_cost=provider_total_cost,
                    currency=currency,
                    pricing_version=pricing_version,
                )
            )

        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Failed to persist request/usage records")
        raise

    return usage is not None


# ---------------------------------------------------------------------------
# Incremental streaming
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StreamingOutcome:
    events: AsyncIterator[str]
    headers: dict[str, str]


async def handle_chat_completion_stream(
    *,
    db: Session,
    context: ApiKeyContext,
    payload: ChatCompletionAPIRequest,
    routing_engine: RoutingEngine,
    gateway_request_id: str,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> StreamingOutcome:
    """Open a provider stream and return formatted SSE output.

    The initial request row is committed before the stream is returned; final
    usage is written later from an independent short-lived session.
    """
    started = time.perf_counter()
    max_output_tokens = _capped_max_tokens(payload.max_completion_tokens)

    provider_request = ProviderRequest(
        model=payload.model,
        messages=payload.messages,
        temperature=payload.temperature,
        max_completion_tokens=max_output_tokens,
        stream=True,
        # Top Billing documents Idempotency-Key for non-streaming only.
        idempotency_key=None,
    )

    try:
        candidates = routing_engine.resolve_candidates(
            tenant_id=context.tenant_id, requested_model=payload.model
        )
    except RoutingError as exc:
        _raise_routing_failure(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            exc=exc,
            started=started,
        )

    primary = candidates[0]
    log_context.tenant_id_var.set(str(context.tenant_id))
    log_context.provider_var.set(primary.provider.provider_type)
    log_context.model_var.set(payload.model)
    _caps = _payload_capabilities(payload)
    if "tools" in _caps:
        raise _capability_rejection(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            param="tools",
            started=started,
        )
    if "vision" in _caps and "vision" not in (primary.model.capabilities or []):
        raise _capability_rejection(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            param="model",
            started=started,
        )
    price = get_active_price(db, primary.model.id)
    if price is None:
        error = GatewayError(
            503,
            "Pricing is not configured for this model",
            error_type="server_error",
            code="pricing_not_configured",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="PriceNotConfigured",
        )
        raise error

    currency_error = _pricing_currency_error(db, context.tenant_id, price)
    if currency_error is not None:
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=currency_error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="PricingCurrencyMismatch",
            currency=price.currency,
            pricing_version=price.version,
        )
        raise currency_error

    reservation_amount = calculate_reservation(
        price,
        estimated_input_tokens=estimate_input_tokens(
            _message_texts(payload.messages)
        ),
        max_output_tokens=max_output_tokens,
    )

    try:
        reservation = wallet_service.reserve(
            db,
            tenant_id=context.tenant_id,
            amount=reservation_amount,
            gateway_request_id=gateway_request_id,
            api_key_id=context.api_key_id,
            daily_spend_cap=context.daily_spend_cap,
            monthly_spend_cap=context.monthly_spend_cap,
            tenant_monthly_spend_cap=context.tenant_monthly_spend_cap,
        )
    except InsufficientBalance as exc:
        error = GatewayError(
            402,
            "Insufficient wallet balance for this request",
            code="insufficient_balance",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="InsufficientBalance",
        )
        raise error from exc
    except WalletNotFound as exc:
        error = GatewayError(
            402,
            "No wallet is configured for this tenant",
            code="wallet_not_found",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="WalletNotFound",
        )
        raise error from exc
    except WalletInactive as exc:
        error = GatewayError(
            403,
            "Wallet is not active",
            code="wallet_inactive",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="WalletInactive",
        )
        raise error from exc
    except SpendCapExceeded as exc:
        error = GatewayError(
            402,
            "Spend limit reached for this request",
            error_type="billing_error",
            code="spend_limit_reached",
        )
        _record_failed_request(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            provider_name=primary.provider.provider_type,
            upstream_request_id=None,
            status_code=error.status_code,
            latency_ms=_elapsed_ms(started),
            error_type="SpendCapExceeded",
            currency=price.currency,
            pricing_version=price.version,
        )
        try:
            from app.services import webhooks as _webhooks

            _day_start, _month_start, _day_label, _month_label = (
                spend_period_bounds()
            )
            _period = _day_label if exc.cap_kind == "daily" else _month_label
            _webhooks.deliver_event(
                db,
                tenant_id=context.tenant_id,
                event_type="spend_cap.reached",
                data={
                    "cap_kind": exc.cap_kind,
                    "api_key_id": str(context.api_key_id),
                    "request_id": gateway_request_id,
                },
                dedup_key=(
                    f"spend-cap:{exc.cap_kind}:{context.api_key_id}:{_period}"
                ),
            )
        except Exception:
            logger.debug("Spend-cap webhook delivery failed", exc_info=True)
        raise error from exc

    billing = StreamBilling(
        tenant_id=context.tenant_id,
        api_key_id=context.api_key_id,
        reservation_id=reservation.id,
        model_id=primary.model.id,
        provider_id=primary.provider.id,
        input_price_per_million=price.input_price_per_million,
        output_price_per_million=price.output_price_per_million,
        pricing_version=price.version,
        currency=price.currency,
        provider_input_price_per_million=price.provider_input_cost_per_million,
        provider_output_price_per_million=price.provider_output_cost_per_million,
    )

    try:
        route = await routing_engine.open_stream(
            tenant_id=context.tenant_id,
            requested_model=payload.model,
            provider_request=provider_request,
        )
    except RoutingError as exc:
        _raise_routing_failure(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            exc=exc,
            started=started,
            reservation=reservation,
        )

    # Commit the initial record *before* waiting for provider output.
    try:
        _start_stream_record(
            db,
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=payload.model,
            served_model=route.model,
            provider_name=route.provider,
            strategy=route.strategy,
            billing=billing,
        )
    except SQLAlchemyError as exc:
        await route.events.aclose()
        logger.exception("Failed to persist initial streaming request record")
        raise GatewayError(
            500,
            "Could not record the request",
            error_type="server_error",
            code="recording_failed",
        ) from exc

    # Prime the first event so upstream auth/credit/rate-limit errors become
    # normal HTTP errors instead of a broken 200 SSE stream.
    try:
        first_event = await _anext_with_disconnect(route.events, is_disconnected)
    except _StreamExhausted:
        first_event = None
    except StopAsyncIteration:
        first_event = None
    except _ClientDisconnected:
        _finalize_stream_record(
            gateway_request_id=gateway_request_id,
            tenant_id=context.tenant_id,
            api_key_id=context.api_key_id,
            status="interrupted",
            usage=None,
            usage_complete=False,
            upstream_request_id=None,
            served_model=route.model,
            error_type="ClientDisconnected",
            latency_ms=_elapsed_ms(started),
            status_code=499,
            billing=billing,
            billing_status_override="reconciliation_required",
        )
        try:
            await asyncio.wait_for(route.events.aclose(), timeout=5.0)
        except Exception:
            logger.debug("Failed to close upstream stream", exc_info=True)
        raise GatewayError(
            499,
            "Client disconnected before the stream started",
            code="client_disconnected",
        )
    except ProviderError as exc:
        error = map_provider_error(exc)
        if isinstance(exc, ProviderTimeoutError):
            # Ambiguous outcome: keep the hold for reconciliation.
            billing_status = "reconciliation_required"
        else:
            try:
                wallet_service.release(
                    db,
                    tenant_id=context.tenant_id,
                    gateway_request_id=gateway_request_id,
                    reason=f"Provider failure before stream: {type(exc).__name__}",
                )
                billing_status = "released"
            except WalletError:
                logger.exception("Failed to release streaming reservation")
                billing_status = "reconciliation_required"

        _finalize_stream_record(
            gateway_request_id=gateway_request_id,
            tenant_id=context.tenant_id,
            api_key_id=context.api_key_id,
            status="failed",
            usage=None,
            usage_complete=False,
            upstream_request_id=exc.upstream_request_id,
            served_model=route.model,
            error_type=type(exc).__name__,
            latency_ms=_elapsed_ms(started),
            status_code=error.status_code,
            billing=billing,
            billing_status_override=billing_status,
        )
        try:
            await route.events.aclose()
        except Exception:
            logger.debug("Failed to close upstream stream", exc_info=True)
        raise error from exc

    upstream_request_id = (
        first_event.upstream_request_id if first_event is not None else None
    )
    served_model = (
        first_event.model
        if first_event is not None and first_event.model
        else route.model
    )

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "X-Gateway-Request-Id": gateway_request_id,
    }
    if upstream_request_id:
        headers["X-Upstream-Request-Id"] = upstream_request_id
    _spend_warning = wallet_service.spend_warning_header(
        db,
        tenant_id=context.tenant_id,
        api_key_id=context.api_key_id,
        daily_spend_cap=context.daily_spend_cap,
        monthly_spend_cap=context.monthly_spend_cap,
        tenant_monthly_spend_cap=context.tenant_monthly_spend_cap,
    )
    if _spend_warning:
        headers["X-Spend-Warning"] = _spend_warning

    return StreamingOutcome(
        events=_stream_events(
            first_event=first_event,
            route=route,
            context=context,
            gateway_request_id=gateway_request_id,
            started=started,
            upstream_request_id=upstream_request_id,
            served_model=served_model,
            billing=billing,
            is_disconnected=is_disconnected,
        ),
        headers=headers,
    )


class _ClientDisconnected(Exception):
    """Internal: the client went away while waiting for an upstream event."""


class _StreamExhausted(Exception):
    """Internal: upstream iterator ended (polling-path StopAsyncIteration)."""


_DISCONNECT_POLL_SECONDS = 0.25


async def _anext_with_disconnect(
    events: AsyncIterator[ProviderStreamEvent],
    is_disconnected: Callable[[], Awaitable[bool]] | None,
) -> ProviderStreamEvent:
    """Await the next upstream event, abandoning the wait on disconnect.

    Starlette's StreamingResponse (ASGI spec >= 2.4 path) has no disconnect
    listener: it only notices a gone client when ``send`` fails, and then
    abandons this iterator without closing it — so a generator suspended
    awaiting the provider would never run its billing finalizer. Polling
    ``is_disconnected`` (when provided) lets us stop promptly instead; the
    shielded anext task keeps the upstream read alive across polls.
    """
    if is_disconnected is None:
        return await events.__anext__()
    task = asyncio.ensure_future(events.__anext__())
    try:
        while True:
            done, _pending = await asyncio.wait(
                {task}, timeout=_DISCONNECT_POLL_SECONDS
            )
            if task in done:
                try:
                    return task.result()
                except StopAsyncIteration as exc:
                    raise _StreamExhausted from exc
            if await is_disconnected():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                raise _ClientDisconnected
    except asyncio.CancelledError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        raise


async def _stream_events(
    *,
    first_event: ProviderStreamEvent | None,
    route: RouteStream,
    context: ApiKeyContext,
    gateway_request_id: str,
    started: float,
    upstream_request_id: str | None,
    served_model: str,
    billing: StreamBilling,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    inner = _stream_events_inner(
        first_event=first_event,
        route=route,
        context=context,
        gateway_request_id=gateway_request_id,
        started=started,
        upstream_request_id=upstream_request_id,
        served_model=served_model,
        billing=billing,
        is_disconnected=is_disconnected,
    )
    if is_disconnected is None:
        try:
            async for chunk in inner:
                yield chunk
        finally:
            # Consumer-initiated close/cancel: ensure the inner generator's
            # finally (billing finalization) actually runs.
            with contextlib.suppress(Exception):
                await inner.aclose()
        return

    async def _watch() -> None:
        # Starlette's StreamingResponse (ASGI >= 2.4) abandons the body
        # iterator on send failure without closing it, so a generator
        # suspended at a yield would never run its billing finalizer.
        # Closing the inner generator on disconnect forces its finally
        # (finalize-first) to run. Concurrent-iteration RuntimeError from
        # aclose() is harmless: the in-loop polling path handles that case.
        try:
            while True:
                await asyncio.sleep(_DISCONNECT_POLL_SECONDS)
                if await is_disconnected():
                    with contextlib.suppress(Exception):
                        await inner.aclose()
                    return
        except asyncio.CancelledError:
            raise

    watchdog = asyncio.ensure_future(_watch())
    try:
        async for chunk in inner:
            yield chunk
    finally:
        watchdog.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watchdog
        with contextlib.suppress(Exception):
            await inner.aclose()


async def _stream_events_inner(
    *,
    first_event: ProviderStreamEvent | None,
    route: RouteStream,
    context: ApiKeyContext,
    gateway_request_id: str,
    started: float,
    upstream_request_id: str | None,
    served_model: str,
    billing: StreamBilling,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    status = "interrupted"
    usage: ProviderUsage | None = None
    error_type: str | None = None
    done_seen = False
    finalized = False
    final_status_code = 200

    def consume(event: ProviderStreamEvent) -> str:
        nonlocal upstream_request_id, served_model, usage, done_seen
        if event.upstream_request_id:
            upstream_request_id = event.upstream_request_id
        if event.model:
            served_model = event.model
        if event.usage is not None:
            usage = event.usage
        if event.type is StreamEventType.DONE:
            done_seen = True
        return _format_stream_event(event)

    try:
        if first_event is not None:
            if first_event.type is StreamEventType.DONE:
                consume(first_event)
            else:
                yield consume(first_event)

        if not done_seen:
            while True:
                try:
                    event = await _anext_with_disconnect(
                        route.events, is_disconnected
                    )
                except (StopAsyncIteration, _StreamExhausted, _ClientDisconnected):
                    break
                if event.type is StreamEventType.DONE:
                    consume(event)
                    break
                yield consume(event)
    except ProviderError as exc:
        status = "failed"
        error_type = type(exc).__name__
        error = map_provider_error(exc)
        final_status_code = error.status_code
        yield _format_stream_error(gateway_request_id, error)
    except Exception:
        status = "failed"
        error_type = "UnexpectedStreamError"
        final_status_code = 502
        logger.exception("Unexpected streaming failure")
        yield _format_stream_error(
            gateway_request_id,
            GatewayError(
                502,
                "The response stream failed",
                error_type="server_error",
                code="stream_failed",
            ),
        )
    finally:
        if status != "failed":
            status = "completed" if done_seen else "interrupted"

        # Finalize BEFORE any await. On client disconnect the surrounding
        # task is cancelled; an await here would immediately re-raise
        # CancelledError and the billing finalizer would never run, leaving
        # the request stuck at reserved/started (invisible to the
        # reconciliation queue, reservation held forever). Finalization is
        # synchronous, so it always lands; upstream close is best-effort.
        finalized = _finalize_stream_record(
            gateway_request_id=gateway_request_id,
            tenant_id=context.tenant_id,
            api_key_id=context.api_key_id,
            status=status,
            usage=usage,
            usage_complete=usage is not None,
            upstream_request_id=upstream_request_id,
            served_model=served_model,
            error_type=error_type,
            latency_ms=_elapsed_ms(started),
            status_code=final_status_code,
            billing=billing,
        )
        try:
            await asyncio.wait_for(route.events.aclose(), timeout=5.0)
        except Exception:
            logger.debug("Failed to close upstream stream", exc_info=True)

    if done_seen and finalized:
        # [DONE] is only emitted after the final billing state is recorded.
        yield format_sse_data("[DONE]")
    elif done_seen:
        yield _format_stream_error(
            gateway_request_id,
            GatewayError(
                502,
                "The response completed but billing finalization failed",
                error_type="server_error",
                code="billing_finalization_failed",
            ),
        )


def _format_stream_event(event: ProviderStreamEvent) -> str:
    if event.type is StreamEventType.KEEPALIVE:
        return format_sse_comment(event.comment or "keep-alive")
    if event.type is StreamEventType.DONE:
        return format_sse_data("[DONE]")
    if event.raw is not None:
        # Forward the provider's own event fields unchanged (id, model, usage...).
        return format_sse_data(json.dumps(event.raw, separators=(",", ":")))

    delta: dict[str, Any] = {}
    if event.role:
        delta["role"] = event.role
    if event.content:
        delta["content"] = event.content
    payload: dict[str, Any] = {
        "object": "chat.completion.chunk",
        "model": event.model,
        "choices": [
            {"index": 0, "delta": delta, "finish_reason": event.finish_reason}
        ],
    }
    if event.response_id:
        payload["id"] = event.response_id
    if event.created is not None:
        payload["created"] = event.created
    if event.usage is not None:
        payload["usage"] = {
            "prompt_tokens": event.usage.input_tokens,
            "completion_tokens": event.usage.output_tokens,
            "total_tokens": event.usage.total_tokens,
        }
        # Providers such as Gemini attach usage metadata to content-bearing
        # chunks; only clear choices for pure usage-only events, otherwise
        # streamed content would be dropped.
        if not (event.content or event.role or event.finish_reason):
            payload["choices"] = []
    return format_sse_data(json.dumps(payload, separators=(",", ":")))


def _format_stream_error(
    gateway_request_id: str, error: GatewayError
) -> str:
    payload = {
        "error": {
            "message": error.message,
            "type": error.error_type,
            "param": error.param,
            "code": error.code,
        },
        "request_id": gateway_request_id,
    }
    return format_sse_data(json.dumps(payload, separators=(",", ":")))


def _start_stream_record(
    db: Session,
    *,
    context: ApiKeyContext,
    gateway_request_id: str,
    requested_model: str,
    served_model: str,
    provider_name: str,
    strategy: str,
    billing: StreamBilling,
) -> None:
    db.add(
        _base_request_row(
            context=context,
            gateway_request_id=gateway_request_id,
            requested_model=requested_model,
            served_model=served_model,
            provider_name=provider_name,
            upstream_request_id=None,
            status_code=200,
            latency_ms=0,
            error_type=None,
            routing_metadata={
                "strategy": strategy,
                "attempts": [
                    {
                        "provider": provider_name,
                        "model": served_model,
                        "success": None,
                    }
                ],
            },
            stream_status="started",
            billing_status="reserved",
            reservation_id=billing.reservation_id,
            currency=billing.currency,
            pricing_version=billing.pricing_version,
        )
    )
    db.commit()


def _finalize_stream_record(
    *,
    gateway_request_id: str,
    tenant_id,
    api_key_id,
    status: str,
    usage: ProviderUsage | None,
    usage_complete: bool,
    upstream_request_id: str | None,
    served_model: str,
    error_type: str | None,
    latency_ms: int,
    status_code: int,
    billing: StreamBilling | None = None,
    billing_status_override: str | None = None,
) -> bool:
    """Finalize the request and persist actual usage in an independent session.

    Settlement is attempted before touching the request row so a failed
    settlement rollback cannot discard the lifecycle update. Returns True only
    when the billing transaction committed.
    """
    session = get_session_factory()()
    committed = False

    input_cost = output_cost = total_cost = None
    provider_input_cost = provider_output_cost = provider_total_cost = None
    settlement_transaction_id = None
    billing_status = billing_status_override

    if billing is not None and billing_status is None:
        if usage is None:
            billing_status = "reconciliation_required"
        else:
            input_cost = (
                Decimal(usage.input_tokens)
                * billing.input_price_per_million
                / Decimal("1000000")
            ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            output_cost = (
                Decimal(usage.output_tokens)
                * billing.output_price_per_million
                / Decimal("1000000")
            ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            total_cost = (input_cost + output_cost).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
            (
                provider_input_cost,
                provider_output_cost,
                provider_total_cost,
            ) = calculate_token_cost(
                billing.provider_input_price_per_million,
                billing.provider_output_price_per_million,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
            try:
                settlement = wallet_service.settle(
                    session,
                    tenant_id=billing.tenant_id,
                    gateway_request_id=gateway_request_id,
                    charge=total_cost,
                    pricing_version=billing.pricing_version,
                    commit=False,
                )
                billing_status = "settled"
                settlement_transaction_id = (
                    settlement.settlement_transaction_id
                )
            except SettlementExceedsReservation:
                session.rollback()
                billing_status = "reconciliation_required"
                logger.error(
                    "Streaming settlement exceeds reservation for %s",
                    gateway_request_id,
                )
            except WalletError:
                session.rollback()
                billing_status = "reconciliation_required"
                logger.exception(
                    "Streaming wallet settlement failed for %s",
                    gateway_request_id,
                )

    try:
        row = session.scalar(
            select(ApiRequest).where(
                ApiRequest.request_id == gateway_request_id
            )
        )
        if row is None:
            return

        row.stream_status = status
        row.usage_complete = usage_complete
        row.latency_ms = latency_ms
        row.billing_status = billing_status
        if upstream_request_id:
            row.upstream_request_id = upstream_request_id
        if served_model:
            row.served_model = served_model
            row.model_name = served_model
        if error_type:
            row.error_type = error_type
        if status == "failed":
            row.status_code = status_code
        if billing_status == "settled":
            row.developer_charge = total_cost
            row.settlement_id = settlement_transaction_id
            if billing is not None:
                row.currency = billing.currency
                row.pricing_version = billing.pricing_version

        if usage is not None:
            existing = session.scalar(
                select(UsageRecord.id).where(
                    UsageRecord.request_id == gateway_request_id
                )
            )
            if existing is None:
                session.add(
                    UsageRecord(
                        tenant_id=tenant_id,
                        api_key_id=api_key_id,
                        provider_id=(
                            billing.provider_id if billing is not None else None
                        ),
                        model_id=(
                            billing.model_id if billing is not None else None
                        ),
                        provider_name=row.provider_name,
                        model_name=served_model,
                        request_id=gateway_request_id,
                        upstream_request_id=upstream_request_id,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        total_tokens=usage.total_tokens,
                        input_cost=input_cost,
                        output_cost=output_cost,
                        total_cost=total_cost,
                        provider_input_cost=provider_input_cost,
                        provider_output_cost=provider_output_cost,
                        provider_total_cost=provider_total_cost,
                        currency=(
                            billing.currency if billing is not None else None
                        ),
                        pricing_version=(
                            billing.pricing_version if billing is not None else None
                        ),
                    )
                )

        session.commit()
        committed = True
    except SQLAlchemyError:
        session.rollback()
        logger.exception(
            "Failed to finalize streaming request record (gateway_request_id=%s)",
            gateway_request_id,
        )
    finally:
        session.close()

    if not committed:
        # The uncertain outcome may have rolled back a settlement. Do not
        # release or settle here: only mark the request for an operator.
        _mark_stream_reconciliation(gateway_request_id)

    return committed


def _mark_stream_reconciliation(gateway_request_id: str) -> None:
    """Idempotently flag a request for reconciliation in a fresh transaction."""
    session = get_session_factory()()
    try:
        row = session.scalar(
            select(ApiRequest).where(
                ApiRequest.request_id == gateway_request_id
            )
        )
        if row is None:
            logger.error(
                "Cannot mark missing request for reconciliation (gateway_request_id=%s)",
                gateway_request_id,
            )
            return
        if row.billing_status == "reconciliation_required":
            return
        row.billing_status = "reconciliation_required"
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception(
            "Failed to mark request for reconciliation (gateway_request_id=%s)",
            gateway_request_id,
        )
    finally:
        session.close()
