"""Model pricing: versioned developer prices and Decimal charge math."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Model, ModelPrice

# Money is stored with 6 decimal places (micro-rupee precision).
MONEY_QUANTUM = Decimal("0.000001")
TOKENS_PER_MILLION = Decimal("1000000")
DEFAULT_SAFETY_MARGIN = Decimal("1.20")


class PriceNotFound(LookupError):
    pass


class PricingModelNotFound(LookupError):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_active_price(
    session: Session,
    model_id: uuid.UUID,
    *,
    at: datetime | None = None,
) -> ModelPrice | None:
    moment = at or _utcnow()
    return session.scalar(
        select(ModelPrice)
        .where(
            ModelPrice.model_id == model_id,
            ModelPrice.is_active.is_(True),
            ModelPrice.effective_from <= moment,
            or_(
                ModelPrice.effective_to.is_(None),
                ModelPrice.effective_to > moment,
            ),
        )
        .order_by(ModelPrice.version.desc())
    )


def get_price_version(
    session: Session, model_id: uuid.UUID, version: int
) -> ModelPrice | None:
    """Return one historical price version, regardless of its active window.

    Reconciliation must price a request with the exact version that was
    recorded when the reservation was created, never today's active price.
    """
    return session.scalar(
        select(ModelPrice).where(
            ModelPrice.model_id == model_id,
            ModelPrice.version == version,
        )
    )


def configure_model_price(
    session: Session,
    *,
    model_id: uuid.UUID,
    input_price_per_million: Decimal,
    output_price_per_million: Decimal,
    currency: str = "INR",
    effective_from: datetime | None = None,
    provider_input_cost_per_million: Decimal | None = None,
    provider_output_cost_per_million: Decimal | None = None,
) -> ModelPrice:
    """Create a new active pricing version, closing the previous one."""
    if session.get(Model, model_id) is None:
        raise PricingModelNotFound(str(model_id))
    if input_price_per_million < 0 or output_price_per_million < 0:
        raise ValueError("prices must be non-negative")

    effective = effective_from or _utcnow()
    current = get_active_price(session, model_id, at=effective)
    if current is not None:
        current.is_active = False
        current.effective_to = effective

    latest_version = (
        session.scalar(
            select(func.max(ModelPrice.version)).where(
                ModelPrice.model_id == model_id
            )
        )
        or 0
    )
    price = ModelPrice(
        model_id=model_id,
        currency=currency.upper(),
        input_price_per_million=input_price_per_million,
        output_price_per_million=output_price_per_million,
        provider_input_cost_per_million=provider_input_cost_per_million,
        provider_output_cost_per_million=provider_output_cost_per_million,
        version=latest_version + 1,
        effective_from=effective,
        is_active=True,
    )
    session.add(price)
    session.commit()
    session.refresh(price)
    return price


def calculate_developer_charge(
    price: ModelPrice, *, input_tokens: int, output_tokens: int
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (input, output, total) charges, quantized to wallet precision."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must be non-negative")

    input_charge = (
        Decimal(input_tokens) * price.input_price_per_million / TOKENS_PER_MILLION
    ).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    output_charge = (
        Decimal(output_tokens)
        * price.output_price_per_million
        / TOKENS_PER_MILLION
    ).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    total = (input_charge + output_charge).quantize(
        MONEY_QUANTUM, rounding=ROUND_HALF_UP
    )
    return input_charge, output_charge, total


def calculate_token_cost(
    input_rate_per_million: Decimal | None,
    output_rate_per_million: Decimal | None,
    *,
    input_tokens: int,
    output_tokens: int,
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Per-component token cost; unknown rates stay unknown (``None``).

    The total is only known when both component rates are known. This is
    used for provider-cost tracking: a missing provider price means the
    cost is unknown, never zero.
    """
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must be non-negative")

    def _component(tokens: int, rate: Decimal | None) -> Decimal | None:
        if rate is None:
            return None
        return (
            Decimal(tokens) * rate / TOKENS_PER_MILLION
        ).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)

    input_cost = _component(input_tokens, input_rate_per_million)
    output_cost = _component(output_tokens, output_rate_per_million)
    total = (
        (input_cost + output_cost).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
        if input_cost is not None and output_cost is not None
        else None
    )
    return input_cost, output_cost, total


def calculate_provider_cost(
    price: ModelPrice, *, input_tokens: int, output_tokens: int
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Provider (upstream) cost components from a versioned price row.

    Kept strictly separate from the developer charge: provider rates come
    from ``provider_*_cost_per_million`` and may be unconfigured (NULL),
    in which case the corresponding cost stays unknown.
    """
    return calculate_token_cost(
        price.provider_input_cost_per_million,
        price.provider_output_cost_per_million,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def estimate_input_tokens(
    texts: Iterable[str],
    *,
    per_message_overhead: int = 4,
    base_overhead: int = 8,
    chars_per_token: int = 3,
) -> int:
    """Conservative upper-bound estimate for text-only requests.

    ``chars_per_token=3`` overestimates typical English (about 4), so the
    reservation is never smaller than the real prompt.
    """
    total = base_overhead
    for text in texts:
        total += len(text) // chars_per_token + per_message_overhead
    return total


def calculate_reservation(
    price: ModelPrice,
    *,
    estimated_input_tokens: int,
    max_output_tokens: int,
    safety_margin: Decimal = DEFAULT_SAFETY_MARGIN,
) -> Decimal:
    """Conservative maximum hold for one request."""
    if estimated_input_tokens < 0 or max_output_tokens < 0:
        raise ValueError("token counts must be non-negative")
    if safety_margin < Decimal("1"):
        raise ValueError("safety margin must be >= 1")

    raw = (
        Decimal(estimated_input_tokens) * price.input_price_per_million
        + Decimal(buffered_output_tokens(max_output_tokens)) * price.output_price_per_million
    ) / TOKENS_PER_MILLION
    return (raw * safety_margin).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def buffered_output_tokens(max_output_tokens: int) -> int:
    """Reservation headroom: max_completion_tokens × RESERVATION_BUFFER + 16.

    Providers can exceed the requested cap slightly (observed with Top
    Billing), so the hold must be larger than the nominal maximum.
    """
    from app.core.config import settings

    factor = Decimal(str(settings.reservation_buffer))
    return int(Decimal(max_output_tokens) * factor) + 16
