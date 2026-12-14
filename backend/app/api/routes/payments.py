"""Wallet top-up endpoints and provider webhooks.

Top-ups are created for the authenticated user's own tenant wallet and
credited **only** by signature-verified, provider-re-fetched webhooks —
never by client-side success callbacks.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user, require_super_admin
from app.db.session import get_db
from app.models import PaymentOrder, PaymentStatus
from app.payments.base import PaymentAdapterError, PaymentNotConfiguredError
from app.payments.dependencies import get_payment_adapter
from app.schemas.payments import (
    PaymentAdminOut,
    TopupCreateOut,
    TopupCreateRequest,
    TopupOrderOut,
    WebhookAckOut,
)
from app.services import payments as payments_service
from app.services.payments import (
    InvalidWebhookSignature,
    PaymentAmountInvalid,
    PaymentCurrencyMismatch,
)
from app.services.wallet import WalletNotFound

public_router = APIRouter(prefix="/v1", tags=["payments"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _order_amount(order: PaymentOrder):
    return payments_service.to_major(order.amount_minor, order.currency)


def _order_out(order: PaymentOrder) -> TopupOrderOut:
    return TopupOrderOut(
        id=order.id,
        provider=order.provider,
        provider_order_id=order.provider_order_id,
        receipt=order.receipt,
        amount_minor=order.amount_minor,
        amount=_order_amount(order),
        currency=order.currency,
        status=order.status.value,
        created_at=order.created_at,
        paid_at=order.paid_at,
    )


@public_router.post(
    "/wallet/topups",
    response_model=TopupCreateOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a wallet top-up payment order (hosted checkout)",
)
async def create_topup(
    payload: TopupCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: UserContext = Depends(get_current_user),
    adapter=Depends(get_payment_adapter),
    db: Session = Depends(get_db),
) -> TopupCreateOut:
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 128):
        raise HTTPException(status_code=422, detail="Invalid Idempotency-Key")
    try:
        order, _created = await payments_service.create_topup_order(
            db,
            adapter,
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            amount_major=payload.amount,
            currency=payload.currency,
            idempotency_key=idempotency_key,
        )
    except PaymentNotConfiguredError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "payment_not_configured", "message": "Online payments are not configured"},
        ) from exc
    except PaymentAmountInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PaymentCurrencyMismatch as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WalletNotFound as exc:
        raise HTTPException(status_code=404, detail="Wallet not found") from exc
    except PaymentAdapterError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "payment_provider_error", "message": "Payment provider could not create the order"},
        ) from exc
    base = _order_out(order)
    return TopupCreateOut(**base.model_dump(), key_id=getattr(adapter, "key_id", ""))


@public_router.get(
    "/wallet/topups",
    response_model=list[TopupOrderOut],
    summary="Own wallet top-up history",
)
def list_my_topups(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TopupOrderOut]:
    rows = db.scalars(
        select(PaymentOrder)
        .where(PaymentOrder.tenant_id == user.tenant_id)
        .order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [_order_out(row) for row in rows]


@public_router.post(
    "/payments/webhook/razorpay",
    response_model=WebhookAckOut,
    summary="Razorpay webhook (signature-verified; credits wallet exactly once)",
)
async def razorpay_webhook(
    request: Request,
    adapter=Depends(get_payment_adapter),
    db: Session = Depends(get_db),
) -> WebhookAckOut:
    if not adapter.is_configured():
        raise HTTPException(
            status_code=503,
            detail={"code": "payment_not_configured", "message": "Online payments are not configured"},
        )
    raw_body = await request.body()
    signature = request.headers.get("x-razorpay-signature")
    event_id = request.headers.get("x-razorpay-event-id")
    try:
        result = await payments_service.process_webhook(
            db,
            adapter,
            raw_body=raw_body,
            signature=signature,
            event_id=event_id,
        )
    except InvalidWebhookSignature as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_signature", "message": "Webhook signature verification failed"},
        ) from exc
    except PaymentAdapterError as exc:
        # Transient provider lookup failure: 503 so the provider retries.
        raise HTTPException(
            status_code=503,
            detail={"code": "payment_verification_pending", "message": "Payment verification temporarily unavailable"},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_webhook", "message": "Invalid webhook payload"},
        ) from exc
    db.rollback()
    return WebhookAckOut(
        received=True,
        status=result["status"],
        credited=bool(result.get("credited")),
    )


@admin_router.get(
    "/payments",
    response_model=list[PaymentAdminOut],
    summary="List payment orders (super-admin)",
)
def admin_list_payments(
    tenant_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[PaymentAdminOut]:
    stmt = select(PaymentOrder)
    if tenant_id is not None:
        stmt = stmt.where(PaymentOrder.tenant_id == tenant_id)
    if status_filter is not None:
        try:
            parsed_status = PaymentStatus(status_filter)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid payment status") from exc
        stmt = stmt.where(PaymentOrder.status == parsed_status)
    rows = db.scalars(
        stmt.order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        PaymentAdminOut(
            **_order_out(row).model_dump(),
            tenant_id=row.tenant_id,
            user_id=row.user_id,
            provider_payment_id=row.provider_payment_id,
            failure_reason=row.failure_reason,
        )
        for row in rows
    ]
