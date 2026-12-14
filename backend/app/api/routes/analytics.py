"""Super-admin usage analytics endpoints.

All routes require a database-backed super-admin JWT. Global aggregates
cover every tenant unless ``tenant_id`` is supplied as a filter. Responses
contain only aggregate counts/tokens/costs/latencies — never API keys,
credentials, prompts, or per-request payloads.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth.context import UserContext
from app.auth.dependencies import require_super_admin
from app.db.session import get_db
from app.schemas.analytics import (
    AnalyticsOverviewOut,
    ErrorsOut,
    LatencyOut,
    ModelAnalyticsRowOut,
    ProviderAnalyticsRowOut,
    UsageBreakdownRowOut,
)
from app.services import analytics as analytics_service

admin_router = APIRouter(prefix="/admin/analytics", tags=["admin"])


def _filters(
    tenant_id: UUID | None,
    start: datetime | None,
    end: datetime | None,
    provider: str | None,
    model: str | None,
    api_key_id: UUID | None = None,
) -> dict:
    try:
        start, end = analytics_service.normalize_range(start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "tenant_id": tenant_id,
        "api_key_id": api_key_id,
        "start": start,
        "end": end,
        "provider": provider,
        "model": model,
    }


def _row_out(row: dict, *, key_name: str):
    return {("provider_name" if key_name == "provider" else "model_name"): row["group_key"], **{k: v for k, v in row.items() if k != "group_key"}}


@admin_router.get(
    "/overview",
    response_model=AnalyticsOverviewOut,
    summary="Request, token, cost and latency overview",
)
def analytics_overview(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AnalyticsOverviewOut:
    data = analytics_service.overview(db, **_filters(tenant_id, start, end, provider, model, api_key_id))
    return AnalyticsOverviewOut(**data)


@admin_router.get(
    "/usage",
    response_model=list[UsageBreakdownRowOut],
    summary="Token usage by provider, model and currency (paginated)",
)
def analytics_usage(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[UsageBreakdownRowOut]:
    rows = analytics_service.usage_breakdown(
        db, **_filters(tenant_id, start, end, provider, model, api_key_id),
        limit=limit, offset=offset,
    )
    return [UsageBreakdownRowOut(**row) for row in rows]


@admin_router.get(
    "/providers",
    response_model=list[ProviderAnalyticsRowOut],
    summary="Per-provider request, token, cost and latency analytics",
)
def analytics_providers(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[ProviderAnalyticsRowOut]:
    rows = analytics_service.provider_breakdown(
        db, **_filters(tenant_id, start, end, provider, model, api_key_id),
        limit=limit, offset=offset,
    )
    return [ProviderAnalyticsRowOut(**_row_out(row, key_name="provider")) for row in rows]


@admin_router.get(
    "/models",
    response_model=list[ModelAnalyticsRowOut],
    summary="Per-model request, token, cost and latency analytics",
)
def analytics_models(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> list[ModelAnalyticsRowOut]:
    rows = analytics_service.model_breakdown(
        db, **_filters(tenant_id, start, end, provider, model, api_key_id),
        limit=limit, offset=offset,
    )
    return [ModelAnalyticsRowOut(**_row_out(row, key_name="model")) for row in rows]


@admin_router.get(
    "/latency",
    response_model=LatencyOut,
    summary="Latency average/median/p95 overall and by provider/model",
)
def analytics_latency(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> LatencyOut:
    data = analytics_service.latency_stats(
        db, **_filters(tenant_id, start, end, provider, model, api_key_id)
    )
    return LatencyOut(**data)


@admin_router.get(
    "/errors",
    response_model=ErrorsOut,
    summary="Error counts by type/status and timeout rate",
)
def analytics_errors(
    tenant_id: UUID | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    _: UserContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> ErrorsOut:
    data = analytics_service.error_stats(
        db, **_filters(tenant_id, start, end, provider, model, api_key_id)
    )
    return ErrorsOut(**data)
