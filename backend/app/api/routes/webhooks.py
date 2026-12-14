"""Tenant outgoing webhook endpoints (JWT, own tenant only).

The signing secret is generated server-side, shown once at creation, and
never returned by read endpoints. Delivery is handled by
`app.services.webhooks` (signed, bounded retries, recorded attempts).
"""

import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import get_current_user
from app.db.session import get_db
from app.models import TenantWebhook
from app.schemas.webhooks import (
    TenantWebhookCreateRequest,
    TenantWebhookCreatedOut,
    TenantWebhookOut,
)

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])

SUPPORTED_EVENTS = {
    "wallet.credited",
    "wallet.low_balance",
    "api_key.revoked",
    "spend_cap.reached",
    "reconciliation.required",
}


def _out(endpoint: TenantWebhook) -> TenantWebhookOut:
    return TenantWebhookOut(
        id=endpoint.id,
        url=endpoint.url,
        events=list(endpoint.events or []),
        enabled=endpoint.enabled,
        created_at=endpoint.created_at,
    )


@router.post(
    "",
    response_model=TenantWebhookCreatedOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an outgoing webhook endpoint (secret shown once)",
)
def create_webhook(
    payload: TenantWebhookCreateRequest,
    user: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenantWebhookCreatedOut:
    if not payload.url.startswith("https://"):
        raise HTTPException(
            status_code=422, detail="Webhook URL must use HTTPS"
        )
    unknown = set(payload.events) - SUPPORTED_EVENTS - {"*"}
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported events: {sorted(unknown)}",
        )
    secret = "whsec_" + secrets.token_urlsafe(32)
    endpoint = TenantWebhook(
        tenant_id=user.tenant_id,
        url=payload.url,
        secret=secret,
        events=list(payload.events),
        enabled=True,
    )
    db.add(endpoint)
    db.commit()
    db.refresh(endpoint)
    return TenantWebhookCreatedOut(**_out(endpoint).model_dump(), secret=secret)


@router.get(
    "",
    response_model=list[TenantWebhookOut],
    summary="List own webhook endpoints (secrets never returned)",
)
def list_webhooks(
    user: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TenantWebhookOut]:
    rows = db.scalars(
        select(TenantWebhook)
        .where(TenantWebhook.tenant_id == user.tenant_id)
        .order_by(TenantWebhook.created_at.desc())
    ).all()
    return [_out(row) for row in rows]


@router.delete(
    "/{endpoint_id}",
    response_model=TenantWebhookOut,
    summary="Disable a webhook endpoint",
)
def disable_webhook(
    endpoint_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenantWebhookOut:
    endpoint = db.scalar(
        select(TenantWebhook).where(
            TenantWebhook.id == endpoint_id,
            TenantWebhook.tenant_id == user.tenant_id,
        )
    )
    if endpoint is None:
        raise HTTPException(status_code=404, detail="Webhook endpoint not found")
    endpoint.enabled = False
    db.commit()
    db.refresh(endpoint)
    return _out(endpoint)
