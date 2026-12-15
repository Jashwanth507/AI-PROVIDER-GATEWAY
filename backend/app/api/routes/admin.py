"""Super-admin management APIs: users, tenants, routing and audit logs."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import require_super_admin
from app.core.config import settings
from app.db.session import get_db
from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.models import (
    ApiKey,
    ApiRequest,
    Provider,
    Tenant,
    TenantStatus,
    TenantWebhook,
    UsageRecord,
    User,
    WebhookDelivery,
)
from app.schemas.admin import (
    AdminTenantDetailOut,
    AdminTenantKeyOut,
    AdminTenantOut,
    AdminTenantUpdateRequest,
    AdminTenantUsageOut,
    AdminUserOut,
    AdminWalletSummaryOut,
    AdminWebhookDeliveryOut,
    AdminWebhookOut,
    AuditLogOut,
    CurrencyTotalOut,
    ProviderBalanceOut,
    RoutingConfigOut,
    RoutingUpdateRequest,
)
from app.services import audit as audit_service
from app.services import routing_config as routing_service
from app.services import wallet as wallet_service
from app.services.wallet import WalletNotFound

admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _tenant_out(tenant: Tenant) -> AdminTenantOut:
    return AdminTenantOut(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        status=tenant.status.value,
        created_at=tenant.created_at,
    )


@admin_router.get(
    "/users",
    response_model=list[AdminUserOut],
    summary="List users across tenants (super-admin)",
)
def list_users(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[AdminUserOut]:
    stmt = select(User, Tenant).join(Tenant, User.tenant_id == Tenant.id)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                User.email.ilike(needle),
                User.full_name.ilike(needle),
                Tenant.name.ilike(needle),
            )
        )
    rows = db.execute(
        stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit).offset(offset)
    ).all()
    return [
        AdminUserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role.value,
            status=user.status.value,
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            created_at=user.created_at,
        )
        for user, tenant in rows
    ]


@admin_router.get(
    "/tenants",
    response_model=list[AdminTenantOut],
    summary="List tenants (super-admin)",
)
def list_tenants(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[AdminTenantOut]:
    stmt = select(Tenant)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(or_(Tenant.name.ilike(needle), Tenant.slug.ilike(needle)))
    tenants = db.scalars(
        stmt.order_by(Tenant.created_at.desc(), Tenant.id.desc()).limit(limit).offset(offset)
    ).all()
    return [_tenant_out(tenant) for tenant in tenants]


@admin_router.get(
    "/tenants/{tenant_id}",
    response_model=AdminTenantDetailOut,
    summary="Tenant detail: wallet, keys, usage summary (super-admin)",
)
def get_tenant(
    tenant_id: UUID,
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AdminTenantDetailOut:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    wallet_summary = None
    try:
        wallet = wallet_service.get_wallet(db, tenant_id)
    except WalletNotFound:
        wallet = None
    if wallet is not None:
        wallet_summary = AdminWalletSummaryOut(
            id=wallet.id,
            balance=wallet.balance,
            reserved_balance=wallet.reserved_balance,
            available_balance=wallet.balance - wallet.reserved_balance,
            currency=wallet.currency,
            status=wallet.status.value,
        )

    keys = db.scalars(
        select(ApiKey)
        .where(ApiKey.tenant_id == tenant_id)
        .order_by(ApiKey.created_at.desc(), ApiKey.id.desc())
        .limit(20)
    ).all()

    total_requests = int(
        db.scalar(
            select(func.count()).select_from(ApiRequest).where(ApiRequest.tenant_id == tenant_id)
        )
        or 0
    )
    total_tokens = int(
        db.scalar(
            select(func.coalesce(func.sum(UsageRecord.total_tokens), 0)).where(
                UsageRecord.tenant_id == tenant_id
            )
        )
        or 0
    )
    charge_rows = db.execute(
        select(UsageRecord.currency, func.coalesce(func.sum(UsageRecord.total_cost), 0))
        .where(UsageRecord.tenant_id == tenant_id)
        .group_by(UsageRecord.currency)
    ).all()

    return AdminTenantDetailOut(
        **_tenant_out(tenant).model_dump(),
        wallet=wallet_summary,
        api_keys=[
            AdminTenantKeyOut(
                id=key.id,
                name=key.name,
                key_prefix=key.key_prefix,
                is_active=key.is_active and key.revoked_at is None,
                expires_at=key.expires_at,
                last_used_at=key.last_used_at,
            )
            for key in keys
        ],
        usage=AdminTenantUsageOut(
            total_requests=total_requests,
            total_tokens=total_tokens,
            developer_charges_by_currency=[
                CurrencyTotalOut(currency=currency or "INR", total=total)
                for currency, total in charge_rows
            ],
        ),
    )


@admin_router.patch(
    "/tenants/{tenant_id}",
    response_model=AdminTenantOut,
    summary="Suspend or activate a tenant (super-admin, audited)",
)
def update_tenant(
    tenant_id: UUID,
    payload: AdminTenantUpdateRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AdminTenantOut:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if tenant.status is TenantStatus.CLOSED:
        raise HTTPException(status_code=409, detail="Closed tenants cannot be reactivated")
    before = {"status": tenant.status.value}
    tenant.status = TenantStatus(payload.status)
    action = "tenant.suspend" if payload.status == "suspended" else "tenant.activate"
    audit_service.record_audit(
        db,
        actor=admin,
        action=action,
        target_type="tenant",
        target_id=str(tenant.id),
        before=before,
        after={"status": tenant.status.value},
    )
    db.commit()
    db.refresh(tenant)
    return _tenant_out(tenant)


@admin_router.get(
    "/routing",
    response_model=RoutingConfigOut,
    summary="Routing configuration and effective provider order (super-admin)",
)
def get_routing(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> RoutingConfigOut:
    overview = routing_service.routing_overview(db)
    db.commit()  # persist the singleton row if it was just created
    return RoutingConfigOut(**overview)


@admin_router.put(
    "/routing",
    response_model=RoutingConfigOut,
    summary="Update routing strategy and per-model provider order (audited)",
)
def update_routing(
    payload: RoutingUpdateRequest,
    admin: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> RoutingConfigOut:
    known_providers = set(db.scalars(select(Provider.id)).all())
    for model_name, provider_ids in payload.provider_order.items():
        unknown = [str(pid) for pid in provider_ids if pid not in known_providers]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown provider ids for {model_name}: {', '.join(unknown)}",
            )
    before_overview = routing_service.routing_overview(db)
    before = {
        "default_strategy": before_overview["default_strategy"],
        "enabled": before_overview["enabled"],
    }
    config = routing_service.update_config(
        db,
        default_strategy=payload.default_strategy,
        enabled=payload.enabled,
        provider_order=payload.provider_order,
    )
    after = {
        "default_strategy": config.default_strategy,
        "enabled": config.enabled,
        "provider_order": config.provider_order,
    }
    audit_service.record_audit(
        db,
        actor=admin,
        action="routing.update",
        target_type="routing",
        target_id="platform",
        before=before,
        after=after,
    )
    db.commit()
    return RoutingConfigOut(**routing_service.routing_overview(db))


@admin_router.get(
    "/audit-logs",
    response_model=list[AuditLogOut],
    summary="Audit trail of privileged actions (super-admin)",
)
def list_audit_logs(
    actor: str | None = Query(default=None, max_length=200),
    action: str | None = Query(default=None, max_length=64),
    target_type: str | None = Query(default=None, max_length=32),
    target_id: str | None = Query(default=None, max_length=64),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    return [
        AuditLogOut.model_validate(entry)
        for entry in audit_service.list_audit_logs(
            db,
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            start=start,
            end=end,
            limit=limit,
            offset=offset,
        )
    ]


@admin_router.get(
    "/provider-balance",
    response_model=ProviderBalanceOut,
    summary="Upstream provider balance, revenue and margin (super-admin)",
)
async def provider_balance(
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
    top_billing: TopBillingClient = Depends(get_top_billing_client),
) -> ProviderBalanceOut:
    provider_cost = Decimal(
        str(
            db.scalar(select(func.coalesce(func.sum(UsageRecord.provider_total_cost), 0)))
            or 0
        )
    )
    revenue = Decimal(
        str(db.scalar(select(func.coalesce(func.sum(UsageRecord.total_cost), 0))) or 0)
    )
    margin = revenue - provider_cost

    balance: Decimal | None = None
    reserved: Decimal | None = None
    estimated = False
    try:
        usage = await top_billing.get_usage()
        raw_balance = usage.get("balance") or {}
        if raw_balance.get("available") is not None:
            balance = Decimal(str(raw_balance["available"]))
        if raw_balance.get("reserved") is not None:
            reserved = Decimal(str(raw_balance["reserved"]))
    except Exception:  # provider unreachable/misconfigured: fall back honestly
        balance = None

    if balance is None:
        estimated = True
        balance = settings.top_billing_starting_credit - provider_cost

    threshold = settings.provider_low_balance_threshold
    return ProviderBalanceOut(
        provider="top_billing",
        currency="INR",
        balance=balance,
        reserved=reserved,
        estimated=estimated,
        starting_credit=settings.top_billing_starting_credit if estimated else None,
        provider_cost=provider_cost,
        user_revenue=revenue,
        margin=margin,
        low_balance_threshold=threshold,
        low_balance=balance < threshold,
        fetched_at=datetime.now(timezone.utc),
    )


@admin_router.get(
    "/webhooks",
    response_model=list[AdminWebhookOut],
    summary="All tenant webhook endpoints (super-admin; secrets never returned)",
)
def list_all_webhooks(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[AdminWebhookOut]:
    counts = dict(
        db.execute(
            select(WebhookDelivery.endpoint_id, func.count()).group_by(
                WebhookDelivery.endpoint_id
            )
        ).all()
    )
    rows = db.execute(
        select(TenantWebhook, Tenant)
        .join(Tenant, TenantWebhook.tenant_id == Tenant.id)
        .order_by(TenantWebhook.created_at.desc(), TenantWebhook.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        AdminWebhookOut(
            id=endpoint.id,
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            url=endpoint.url,
            events=endpoint.events or [],
            enabled=endpoint.enabled,
            created_at=endpoint.created_at,
            delivery_count=int(counts.get(endpoint.id, 0)),
        )
        for endpoint, tenant in rows
    ]


@admin_router.get(
    "/webhook-deliveries",
    response_model=list[AdminWebhookDeliveryOut],
    summary="Recent tenant webhook delivery attempts (super-admin)",
)
def list_all_webhook_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[AdminWebhookDeliveryOut]:
    rows = db.execute(
        select(WebhookDelivery, TenantWebhook, Tenant)
        .join(TenantWebhook, WebhookDelivery.endpoint_id == TenantWebhook.id)
        .join(Tenant, WebhookDelivery.tenant_id == Tenant.id)
        .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        AdminWebhookDeliveryOut(
            id=delivery.id,
            endpoint_id=delivery.endpoint_id,
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            event_type=delivery.event_type,
            status=delivery.status,
            attempts=delivery.attempts,
            last_error=delivery.last_error,
            delivered_at=delivery.delivered_at,
            created_at=delivery.created_at,
        )
        for delivery, _endpoint, tenant in rows
    ]
