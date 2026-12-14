"""Wallet top-up payments: order creation and verified webhook crediting.

Safety invariants:
- A wallet is credited **only** from a signature-verified webhook whose
  payment was re-fetched from the provider and matches the stored order
  on id, amount, currency and captured status. Client-side success
  messages are never consulted.
- Crediting is exactly-once: webhook events are deduplicated by provider
  event id, order status transitions are guarded under a row lock, and
  the wallet credit itself carries idempotency key
  `credit:payment:{order_id}` inside the same transaction as the order
  status transition.
- Amount/currency mismatches never credit. Transient provider fetch
  failures surface as retryable errors (the webhook row rolls back, so
  Razorpay's 24h retry redelivers cleanly).
- Refunds are recorded (`status=refunded`) but never auto-debit the
  wallet; clawback is an audited admin adjustment decision.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import PaymentOrder, PaymentStatus, PaymentWebhookEvent
from app.payments.base import (
    PaymentAdapter,
    PaymentAdapterError,
)
from app.services import wallet as wallet_service
from app.services.pricing import MONEY_QUANTUM
from app.services.wallet import WalletNotFound

logger = logging.getLogger(__name__)

_CURRENCY_EXPONENTS = {"JPY": 0, "KWD": 3, "BHD": 3, "OMR": 3}


class InvalidWebhookSignature(Exception):
    """Webhook signature verification failed."""


class PaymentAmountInvalid(ValueError):
    pass


class PaymentCurrencyMismatch(ValueError):
    pass


def currency_exponent(currency: str) -> int:
    return _CURRENCY_EXPONENTS.get(currency.upper(), 2)


def to_minor(amount_major: Decimal, currency: str) -> int:
    exponent = currency_exponent(currency)
    quantum = Decimal(1).scaleb(-exponent)
    quantized = amount_major.quantize(quantum, rounding=ROUND_HALF_UP)
    return int(quantized.scaleb(exponent))


def to_major(amount_minor: int, currency: str) -> Decimal:
    return (Decimal(amount_minor).scaleb(-currency_exponent(currency))).quantize(
        MONEY_QUANTUM, rounding=ROUND_HALF_UP
    )


async def create_topup_order(
    session: Session,
    adapter: PaymentAdapter,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    amount_major: Decimal,
    currency: str | None,
    idempotency_key: str | None,
) -> tuple[PaymentOrder, bool]:
    """Create a provider order for a wallet top-up. Returns (order, created)."""
    if not adapter.is_configured():
        from app.payments.base import PaymentNotConfiguredError

        raise PaymentNotConfiguredError("Payment provider is not configured")

    wallet = wallet_service.get_wallet(session, tenant_id)
    resolved_currency = (currency or wallet.currency).upper()
    if resolved_currency != wallet.currency:
        raise PaymentCurrencyMismatch(
            "Top-up currency must match the wallet currency"
        )

    amount = Decimal(amount_major).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    if amount < settings.payment_min_amount or amount > settings.payment_max_amount:
        raise PaymentAmountInvalid(
            f"Top-up amount must be between {settings.payment_min_amount} and {settings.payment_max_amount}"
        )

    if idempotency_key:
        existing = session.scalar(
            select(PaymentOrder).where(
                PaymentOrder.tenant_id == tenant_id,
                PaymentOrder.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing, False

    amount_minor = to_minor(amount, resolved_currency)
    receipt = f"gw{uuid.uuid4().hex[:30]}"
    created = await adapter.create_order(
        amount_minor=amount_minor,
        currency=resolved_currency,
        receipt=receipt,
        notes={"tenant_id": str(tenant_id)},
    )
    if created.amount_minor != amount_minor or created.currency != resolved_currency:
        raise PaymentAdapterError(
            "Payment provider returned a mismatched order"
        )

    order = PaymentOrder(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        user_id=user_id,
        provider=adapter.provider_name,
        provider_order_id=created.provider_order_id,
        receipt=receipt,
        amount_minor=amount_minor,
        currency=resolved_currency,
        status=PaymentStatus.CREATED,
        idempotency_key=idempotency_key,
    )
    session.add(order)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if idempotency_key:
            existing = session.scalar(
                select(PaymentOrder).where(
                    PaymentOrder.tenant_id == tenant_id,
                    PaymentOrder.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return existing, False
        raise
    session.refresh(order)
    return order, True


def _parse_webhook(raw_body: bytes) -> dict:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid webhook JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("Invalid webhook payload")
    return payload


def _entity(payload: dict, kind: str) -> dict:
    try:
        entity = payload.get("payload", {}).get(kind, {}).get("entity", {})
    except AttributeError:
        return {}
    return entity if isinstance(entity, dict) else {}


async def process_webhook(
    session: Session,
    adapter: PaymentAdapter,
    *,
    raw_body: bytes,
    signature: str | None,
    event_id: str | None,
) -> dict:
    """Verify and process one provider webhook. Exactly-once crediting."""
    if not adapter.verify_webhook_signature(raw_body, signature):
        raise InvalidWebhookSignature("Webhook signature verification failed")

    payload = _parse_webhook(raw_body)
    event_type = str(payload.get("event") or "")
    payment_entity = _entity(payload, "payment")
    order_entity = _entity(payload, "order")

    provider_payment_id = (
        str(payment_entity["id"]) if payment_entity.get("id") else None
    )
    provider_order_id = (
        str(payment_entity.get("order_id") or order_entity.get("id") or "")
        or None
    )
    amount_minor = payment_entity.get("amount", order_entity.get("amount"))
    currency = payment_entity.get("currency") or order_entity.get("currency")
    payment_status = payment_entity.get("status")

    dedup_id = event_id or (
        f"noid:{provider_payment_id or provider_order_id}:{event_type}:{payment_status}"
    )

    event_row = PaymentWebhookEvent(
        provider=adapter.provider_name,
        provider_event_id=dedup_id,
        event_type=event_type,
        provider_order_id=provider_order_id,
        provider_payment_id=provider_payment_id,
        amount_minor=int(amount_minor) if amount_minor is not None else None,
        currency=str(currency) if currency else None,
        payment_status=str(payment_status) if payment_status else None,
        signature_verified=True,
        processed=False,
    )
    session.add(event_row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return {"status": "duplicate", "credited": False, "payment_id": None}

    if not provider_order_id:
        event_row.processed = True
        session.commit()
        return {"status": "ignored", "credited": False, "payment_id": None}

    order = session.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.provider == adapter.provider_name,
            PaymentOrder.provider_order_id == provider_order_id,
        )
        .with_for_update()
    )
    if order is None:
        event_row.processed = True
        session.commit()
        logger.warning(
            "Payment webhook for unknown order (event=%s)", event_type
        )
        return {"status": "ignored", "credited": False, "payment_id": None}

    event_row.payment_id = order.id

    if event_type in ("payment.captured", "order.paid"):
        if order.status is PaymentStatus.PAID:
            event_row.processed = True
            session.commit()
            return {"status": "already_paid", "credited": False, "payment_id": str(order.id)}
        if order.status is PaymentStatus.REFUNDED:
            event_row.processed = True
            session.commit()
            return {"status": "ignored_refunded", "credited": False, "payment_id": str(order.id)}

        # Verify against the stored order before trusting the webhook body.
        if (
            amount_minor is None
            or int(amount_minor) != order.amount_minor
            or str(currency or "").upper() != order.currency
            or not provider_payment_id
        ):
            order.status = PaymentStatus.FAILED
            order.failure_reason = "amount_or_currency_mismatch"
            event_row.processed = True
            session.commit()
            logger.warning(
                "Payment webhook amount/currency mismatch for order %s", order.id
            )
            return {"status": "rejected_mismatch", "credited": False, "payment_id": str(order.id)}

        # Re-fetch from the provider: never credit on webhook body alone.
        fetched = await adapter.fetch_payment(provider_payment_id)
        if (
            fetched.status != "captured"
            or fetched.amount_minor != order.amount_minor
            or fetched.currency != order.currency
            or fetched.provider_order_id != order.provider_order_id
        ):
            order.status = PaymentStatus.FAILED
            order.failure_reason = "provider_verification_failed"
            event_row.processed = True
            session.commit()
            return {"status": "rejected_unverified", "credited": False, "payment_id": str(order.id)}

        wallet_service.credit(
            session,
            tenant_id=order.tenant_id,
            amount=to_major(order.amount_minor, order.currency),
            reason=(
                f"Razorpay payment {provider_payment_id} "
                f"for order {order.provider_order_id}"
            ),
            operation_id=f"payment:{order.id}",
            actor="razorpay webhook",
            commit=False,
        )
        order.status = PaymentStatus.PAID
        order.provider_payment_id = provider_payment_id
        order.paid_at = datetime.now(timezone.utc)
        order.failure_reason = None
        event_row.processed = True
        session.commit()

        from app.services import webhooks as _webhooks

        _webhooks.deliver_event(
            session,
            tenant_id=order.tenant_id,
            event_type="wallet.credited",
            data={
                "payment_id": str(order.id),
                "provider_payment_id": provider_payment_id,
                "amount_minor": order.amount_minor,
                "currency": order.currency,
                "amount": str(to_major(order.amount_minor, order.currency)),
            },
            dedup_key=f"payment:{order.id}",
        )
        return {"status": "credited", "credited": True, "payment_id": str(order.id)}

    if event_type == "payment.failed":
        if order.status not in (PaymentStatus.PAID, PaymentStatus.REFUNDED):
            order.status = PaymentStatus.FAILED
            order.failure_reason = "payment_failed"
        event_row.processed = True
        session.commit()
        return {"status": "failed_recorded", "credited": False, "payment_id": str(order.id)}

    if event_type == "payment.authorized":
        if order.status is PaymentStatus.CREATED:
            order.status = PaymentStatus.PENDING
        event_row.processed = True
        session.commit()
        return {"status": "authorized", "credited": False, "payment_id": str(order.id)}

    if event_type in ("refund.created", "refund.processed"):
        if order.status is PaymentStatus.PAID:
            # Recorded only: wallet clawback is an audited admin decision,
            # never an automatic debit that could drive balances negative.
            order.status = PaymentStatus.REFUNDED
        event_row.processed = True
        session.commit()
        return {"status": "refund_recorded", "credited": False, "payment_id": str(order.id)}

    event_row.processed = True
    session.commit()
    return {"status": "ignored", "credited": False, "payment_id": str(order.id)}
