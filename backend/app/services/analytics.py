"""Usage analytics aggregations over api_requests + usage_records.

Read-only reporting over data the gateway already records. Conventions:

* Canonical request time is ``api_requests.created_at``; the completion
  time (when needed) is derived as ``created_at + latency_ms`` — the
  gateway stores measured latency, and this avoids a schema change.
* Usage is authoritative provider-reported usage only. Estimated tokens
  (used for reservations) are never stored as usage and never counted here.
* Money is aggregated **per currency** and never combined across
  currencies. Margin is reported only for currencies where both the
  developer charge and the provider cost are known.
* Unknown costs stay unknown: requests without a usage row, usage rows
  without a developer cost, and usage rows without a provider cost are
  counted separately instead of being treated as zero.
"""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models import ApiRequest, UsageRecord

MAX_RANGE_DAYS = 366


def normalize_range(
    start: datetime | None, end: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Normalize naive datetimes to UTC and validate the range."""

    def _norm(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    start, end = _norm(start), _norm(end)
    if start is not None and end is not None:
        if end < start:
            raise ValueError("end must not be before start")
        if (end - start).days > MAX_RANGE_DAYS:
            raise ValueError(
                f"date range must not exceed {MAX_RANGE_DAYS} days"
            )
    return start, end


def _apply_filters(stmt, *, tenant_id, start, end, provider, model, api_key_id=None):
    if tenant_id is not None:
        stmt = stmt.where(ApiRequest.tenant_id == tenant_id)
    if api_key_id is not None:
        stmt = stmt.where(ApiRequest.api_key_id == api_key_id)
    if start is not None:
        stmt = stmt.where(ApiRequest.created_at >= start)
    if end is not None:
        stmt = stmt.where(ApiRequest.created_at <= end)
    if provider is not None:
        stmt = stmt.where(ApiRequest.provider_name == provider)
    if model is not None:
        stmt = stmt.where(
            or_(
                ApiRequest.served_model == model,
                ApiRequest.model_name == model,
            )
        )
    return stmt


def _success_condition():
    return or_(
        and_(
            ApiRequest.stream_status.is_(None),
            ApiRequest.status_code >= 200,
            ApiRequest.status_code < 300,
        ),
        ApiRequest.stream_status == "completed",
    )


def _failed_condition():
    return or_(
        ApiRequest.status_code >= 400,
        ApiRequest.stream_status == "failed",
    )


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _money(value) -> Decimal | None:
    return None if value is None else Decimal(value)


def _currency_totals(rows) -> list[dict]:
    return [
        {"currency": currency, "total": _money(total)}
        for currency, total in rows
        if currency is not None and total is not None
    ]


def _margin_by_currency(dev_rows, prov_rows) -> list[dict]:
    dev = {c: Decimal(t) for c, t in dev_rows if c is not None and t is not None}
    prov = {c: Decimal(t) for c, t in prov_rows if c is not None and t is not None}
    return [
        {"currency": currency, "total": dev[currency] - prov[currency]}
        for currency in sorted(dev.keys() & prov.keys())
    ]


def overview(
    session: Session,
    *,
    tenant_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    start, end = normalize_range(start, end)
    success = _success_condition()
    failed = _failed_condition()
    interrupted = ApiRequest.stream_status == "interrupted"
    streaming = ApiRequest.stream_status.is_not(None)

    counts_stmt = _apply_filters(
        select(
            func.count().label("total"),
            func.sum(case((success, 1), else_=0)).label("successful"),
            func.sum(case((failed, 1), else_=0)).label("failed"),
            func.sum(case((interrupted, 1), else_=0)).label("interrupted"),
            func.sum(case((streaming, 1), else_=0)).label("streaming"),
            func.avg(ApiRequest.latency_ms).label("avg_latency"),
        ),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    row = session.execute(counts_stmt).mappings().first() or {}
    total = int(row.get("total") or 0)
    successful = int(row.get("successful") or 0)
    failed_count = int(row.get("failed") or 0)

    usage_join = and_(
        UsageRecord.request_id == ApiRequest.request_id,
        UsageRecord.tenant_id == ApiRequest.tenant_id,
    )
    usage_stmt = _apply_filters(
        select(
            func.count(UsageRecord.id).label("usage_rows"),
            func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(UsageRecord.total_tokens), 0).label("total_tokens"),
            func.sum(
                case((UsageRecord.total_cost.is_(None), 1), else_=0)
            ).label("usage_without_cost"),
            func.sum(
                case((UsageRecord.provider_total_cost.is_(None), 1), else_=0)
            ).label("provider_cost_unknown"),
        ).select_from(ApiRequest).join(UsageRecord, usage_join),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    urow = session.execute(usage_stmt).mappings().first() or {}

    dev_stmt = _apply_filters(
        select(ApiRequest.currency, func.sum(ApiRequest.developer_charge))
        .where(ApiRequest.developer_charge.is_not(None),
               ApiRequest.currency.is_not(None))
        .group_by(ApiRequest.currency),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    dev_rows = [(c, t) for c, t in session.execute(dev_stmt).all()]

    prov_stmt = _apply_filters(
        select(UsageRecord.currency, func.sum(UsageRecord.provider_total_cost))
        .select_from(ApiRequest).join(UsageRecord, usage_join)
        .where(UsageRecord.provider_total_cost.is_not(None),
               UsageRecord.currency.is_not(None))
        .group_by(UsageRecord.currency),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    prov_rows = [(c, t) for c, t in session.execute(prov_stmt).all()]

    usage_rows = int(urow.get("usage_rows") or 0)
    return {
        "total_requests": total,
        "successful_requests": successful,
        "failed_requests": failed_count,
        "interrupted_requests": int(row.get("interrupted") or 0),
        "streaming_requests": int(row.get("streaming") or 0),
        "non_streaming_requests": total - int(row.get("streaming") or 0),
        "success_rate": _rate(successful, total),
        "failure_rate": _rate(failed_count, total),
        "input_tokens": int(urow.get("input_tokens") or 0),
        "output_tokens": int(urow.get("output_tokens") or 0),
        "total_tokens": int(urow.get("total_tokens") or 0),
        "average_latency_ms": (
            float(row["avg_latency"]) if row.get("avg_latency") is not None else None
        ),
        "developer_charges_by_currency": _currency_totals(dev_rows),
        "provider_costs_by_currency": _currency_totals(prov_rows),
        "margin_by_currency": _margin_by_currency(dev_rows, prov_rows),
        "requests_without_usage": total - usage_rows,
        "usage_without_developer_cost": int(urow.get("usage_without_cost") or 0),
        "provider_cost_unknown_count": int(urow.get("provider_cost_unknown") or 0),
    }


def usage_breakdown(
    session: Session,
    *,
    tenant_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    provider: str | None = None,
    model: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    start, end = normalize_range(start, end)
    usage_join = and_(
        UsageRecord.request_id == ApiRequest.request_id,
        UsageRecord.tenant_id == ApiRequest.tenant_id,
    )
    stmt = _apply_filters(
        select(
            func.coalesce(UsageRecord.provider_name, ApiRequest.provider_name)
            .label("provider_name"),
            func.coalesce(
                UsageRecord.model_name,
                ApiRequest.served_model,
                ApiRequest.model_name,
            ).label("model_name"),
            func.coalesce(UsageRecord.currency, ApiRequest.currency)
            .label("currency"),
            func.count(UsageRecord.id).label("requests"),
            func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(UsageRecord.total_tokens), 0).label("total_tokens"),
            func.sum(UsageRecord.total_cost).label("developer_charges"),
            func.sum(UsageRecord.provider_total_cost).label("provider_costs"),
            func.sum(
                case((UsageRecord.provider_total_cost.is_(None), 1), else_=0)
            ).label("provider_cost_unknown"),
        )
        .select_from(ApiRequest).join(UsageRecord, usage_join)
        .group_by(
            func.coalesce(UsageRecord.provider_name, ApiRequest.provider_name),
            func.coalesce(
                UsageRecord.model_name,
                ApiRequest.served_model,
                ApiRequest.model_name,
            ),
            func.coalesce(UsageRecord.currency, ApiRequest.currency),
        )
        .order_by(
            func.coalesce(func.sum(UsageRecord.total_tokens), 0).desc(),
            func.coalesce(UsageRecord.provider_name, ApiRequest.provider_name),
            func.coalesce(
                UsageRecord.model_name,
                ApiRequest.served_model,
                ApiRequest.model_name,
            ),
            func.coalesce(UsageRecord.currency, ApiRequest.currency),
        )
        .limit(limit)
        .offset(offset),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    return [
        {
            "provider_name": r["provider_name"],
            "model_name": r["model_name"],
            "currency": r["currency"],
            "requests": int(r["requests"] or 0),
            "input_tokens": int(r["input_tokens"] or 0),
            "output_tokens": int(r["output_tokens"] or 0),
            "total_tokens": int(r["total_tokens"] or 0),
            "developer_charges": _money(r["developer_charges"]),
            "provider_costs": _money(r["provider_costs"]),
            "provider_cost_unknown_count": int(r["provider_cost_unknown"] or 0),
        }
        for r in session.execute(stmt).mappings().all()
    ]


def _grouped_breakdown(
    session: Session,
    *,
    group_column,
    tenant_id, start, end, provider, model, limit, offset, api_key_id=None,
) -> list[dict]:
    start, end = normalize_range(start, end)
    success = _success_condition()
    failed = _failed_condition()
    usage_join = and_(
        UsageRecord.request_id == ApiRequest.request_id,
        UsageRecord.tenant_id == ApiRequest.tenant_id,
    )

    main_stmt = _apply_filters(
        select(
            group_column.label("group_key"),
            func.count().label("requests"),
            func.sum(case((success, 1), else_=0)).label("successful"),
            func.sum(case((failed, 1), else_=0)).label("failed"),
            func.sum(case((ApiRequest.stream_status == "interrupted", 1), else_=0)).label("interrupted"),
            func.avg(ApiRequest.latency_ms).label("avg_latency"),
        ).group_by(group_column),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    main_rows = list(session.execute(main_stmt).mappings().all())

    token_stmt = _apply_filters(
        select(
            group_column.label("group_key"),
            func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(UsageRecord.total_tokens), 0).label("total_tokens"),
        )
        .select_from(ApiRequest).join(UsageRecord, usage_join)
        .group_by(group_column),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    tokens = {r["group_key"]: r for r in session.execute(token_stmt).mappings().all()}

    dev_stmt = _apply_filters(
        select(group_column.label("group_key"), ApiRequest.currency,
               func.sum(ApiRequest.developer_charge).label("amount"))
        .where(ApiRequest.developer_charge.is_not(None),
               ApiRequest.currency.is_not(None))
        .group_by(group_column, ApiRequest.currency),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    dev_by_group: dict = defaultdict(list)
    for r in session.execute(dev_stmt).mappings().all():
        dev_by_group[r["group_key"]].append(
            {"currency": r["currency"], "total": _money(r["amount"])}
        )

    prov_stmt = _apply_filters(
        select(group_column.label("group_key"), UsageRecord.currency,
               func.sum(UsageRecord.provider_total_cost).label("amount"))
        .select_from(ApiRequest).join(UsageRecord, usage_join)
        .where(UsageRecord.provider_total_cost.is_not(None),
               UsageRecord.currency.is_not(None))
        .group_by(group_column, UsageRecord.currency),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    prov_by_group: dict = defaultdict(list)
    for r in session.execute(prov_stmt).mappings().all():
        prov_by_group[r["group_key"]].append(
            {"currency": r["currency"], "total": _money(r["amount"])}
        )

    rows = []
    for r in main_rows:
        key = r["group_key"]
        t = tokens.get(key) or {}
        total = int(r["requests"] or 0)
        rows.append(
            {
                "group_key": key,
                "requests": total,
                "successful_requests": int(r["successful"] or 0),
                "failed_requests": int(r["failed"] or 0),
                "interrupted_requests": int(r["interrupted"] or 0),
                "success_rate": _rate(int(r["successful"] or 0), total),
                "input_tokens": int(t.get("input_tokens") or 0),
                "output_tokens": int(t.get("output_tokens") or 0),
                "total_tokens": int(t.get("total_tokens") or 0),
                "average_latency_ms": (
                    float(r["avg_latency"]) if r.get("avg_latency") is not None else None
                ),
                "developer_charges_by_currency": sorted(
                    dev_by_group.get(key, []), key=lambda item: item["currency"] or ""
                ),
                "provider_costs_by_currency": sorted(
                    prov_by_group.get(key, []), key=lambda item: item["currency"] or ""
                ),
            }
        )
    rows.sort(key=lambda item: (-item["requests"], str(item["group_key"])))
    return rows[offset : offset + limit]


def provider_breakdown(session: Session, **kwargs) -> list[dict]:
    return _grouped_breakdown(
        session, group_column=ApiRequest.provider_name, **kwargs
    )


def model_breakdown(session: Session, **kwargs) -> list[dict]:
    return _grouped_breakdown(
        session,
        group_column=func.coalesce(ApiRequest.served_model, ApiRequest.model_name),
        **kwargs,
    )


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, int(-(-pct * len(ordered) // 1)))  # ceil(pct * n)
    index = min(rank, len(ordered)) - 1
    return float(ordered[index])


def latency_stats(
    session: Session,
    *,
    tenant_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    start, end = normalize_range(start, end)
    values_stmt = _apply_filters(
        select(ApiRequest.latency_ms).where(ApiRequest.latency_ms.is_not(None)),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    values = [int(v) for (v,) in session.execute(values_stmt).all()]

    by_provider_stmt = _apply_filters(
        select(ApiRequest.provider_name, func.avg(ApiRequest.latency_ms),
               func.count(ApiRequest.latency_ms))
        .where(ApiRequest.latency_ms.is_not(None))
        .group_by(ApiRequest.provider_name)
        .order_by(ApiRequest.provider_name),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    by_provider = [
        {
            "provider_name": name,
            "count": int(count or 0),
            "average_ms": float(avg) if avg is not None else None,
        }
        for name, avg, count in session.execute(by_provider_stmt).all()
    ]

    model_col = func.coalesce(ApiRequest.served_model, ApiRequest.model_name)
    by_model_stmt = _apply_filters(
        select(model_col.label("model_name"), func.avg(ApiRequest.latency_ms),
               func.count(ApiRequest.latency_ms))
        .where(ApiRequest.latency_ms.is_not(None))
        .group_by(model_col)
        .order_by(model_col),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    by_model = [
        {
            "model_name": name,
            "count": int(count or 0),
            "average_ms": float(avg) if avg is not None else None,
        }
        for name, avg, count in session.execute(by_model_stmt).all()
    ]

    return {
        "count": len(values),
        "average_ms": float(statistics.fmean(values)) if values else None,
        "median_ms": float(statistics.median(values)) if values else None,
        "p95_ms": _percentile(values, 0.95),
        "by_provider": by_provider,
        "by_model": by_model,
    }


def error_stats(
    session: Session,
    *,
    tenant_id: uuid.UUID | None = None,
    api_key_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    start, end = normalize_range(start, end)
    total_stmt = _apply_filters(
        select(func.count()).select_from(ApiRequest),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    total = int(session.execute(total_stmt).scalar() or 0)

    timeout_stmt = _apply_filters(
        select(func.count()).select_from(ApiRequest).where(
            func.lower(ApiRequest.error_type).like("%timeout%")
        ),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    timeout_count = int(session.execute(timeout_stmt).scalar() or 0)

    by_type_stmt = _apply_filters(
        select(ApiRequest.error_type, func.count())
        .where(ApiRequest.error_type.is_not(None))
        .group_by(ApiRequest.error_type)
        .order_by(func.count().desc(), ApiRequest.error_type),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    by_error_type = [
        {"error_type": name, "count": int(count)}
        for name, count in session.execute(by_type_stmt).all()
    ]

    by_status_stmt = _apply_filters(
        select(ApiRequest.status_code, func.count())
        .group_by(ApiRequest.status_code)
        .order_by(ApiRequest.status_code),
        tenant_id=tenant_id, start=start, end=end, provider=provider, model=model, api_key_id=api_key_id,
    )
    by_status_code = [
        {"status_code": int(code), "count": int(count)}
        for code, count in session.execute(by_status_stmt).all()
    ]

    return {
        "total_requests": total,
        "timeout_count": timeout_count,
        "timeout_rate": _rate(timeout_count, total),
        "by_error_type": by_error_type,
        "by_status_code": by_status_code,
    }


# ---------------------------------------------------------------------------
# Tenant (developer) usage summary
# ---------------------------------------------------------------------------
# Developers see their own tenant's requests, tokens and *their* charges.
# Provider costs and margin are deliberately excluded: those are the
# operator's commercial data.


def daily_series(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    start: datetime,
    end: datetime,
) -> list[dict]:
    """Requests, failures, tokens and charges per UTC day (only days with data)."""
    start, end = normalize_range(start, end)
    day = func.date(ApiRequest.created_at)
    failed = _failed_condition()
    base = _apply_filters(
        select(
            day.label("day"),
            func.count().label("requests"),
            func.sum(case((failed, 1), else_=0)).label("failed"),
        ).group_by(day),
        tenant_id=tenant_id, start=start, end=end, provider=None, model=None,
    )
    rows: dict[str, dict] = {}
    for r in session.execute(base).mappings().all():
        key = str(r["day"])
        rows[key] = {
            "date": key,
            "requests": int(r["requests"] or 0),
            "failed_requests": int(r["failed"] or 0),
            "total_tokens": 0,
            "charges_by_currency": [],
        }

    usage_join = and_(
        UsageRecord.request_id == ApiRequest.request_id,
        UsageRecord.tenant_id == ApiRequest.tenant_id,
    )
    token_stmt = _apply_filters(
        select(day.label("day"), func.coalesce(func.sum(UsageRecord.total_tokens), 0).label("tokens"))
        .select_from(ApiRequest).join(UsageRecord, usage_join)
        .group_by(day),
        tenant_id=tenant_id, start=start, end=end, provider=None, model=None,
    )
    for r in session.execute(token_stmt).mappings().all():
        if str(r["day"]) in rows:
            rows[str(r["day"])]["total_tokens"] = int(r["tokens"] or 0)

    charge_stmt = _apply_filters(
        select(day.label("day"), ApiRequest.currency, func.sum(ApiRequest.developer_charge).label("amount"))
        .where(ApiRequest.developer_charge.is_not(None), ApiRequest.currency.is_not(None))
        .group_by(day, ApiRequest.currency),
        tenant_id=tenant_id, start=start, end=end, provider=None, model=None,
    )
    for r in session.execute(charge_stmt).mappings().all():
        if str(r["day"]) in rows:
            rows[str(r["day"])]["charges_by_currency"].append(
                {"currency": r["currency"], "total": _money(r["amount"])}
            )
    return [rows[key] for key in sorted(rows)]


def recent_requests(session: Session, *, tenant_id: uuid.UUID, limit: int = 10) -> list[dict]:
    stmt = (
        select(ApiRequest)
        .where(ApiRequest.tenant_id == tenant_id)
        .order_by(ApiRequest.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "request_id": r.request_id,
            "created_at": r.created_at,
            "model_name": r.served_model or r.model_name or r.requested_model,
            "provider_name": r.provider_name,
            "status_code": r.status_code,
            "stream_status": r.stream_status,
            "latency_ms": r.latency_ms,
            "error_type": r.error_type,
            "developer_charge": r.developer_charge,
            "currency": r.currency,
        }
        for r in session.execute(stmt).scalars().all()
    ]


def tenant_usage_summary(
    session: Session, *, tenant_id: uuid.UUID, start: datetime, end: datetime
) -> dict:
    over = overview(session, tenant_id=tenant_id, start=start, end=end)
    models = model_breakdown(
        session, tenant_id=tenant_id, start=start, end=end, provider=None, model=None,
        limit=10, offset=0,
    )
    errors = error_stats(session, tenant_id=tenant_id, start=start, end=end)
    return {
        "start": start,
        "end": end,
        "total_requests": over["total_requests"],
        "successful_requests": over["successful_requests"],
        "failed_requests": over["failed_requests"],
        "success_rate": over["success_rate"],
        "input_tokens": over["input_tokens"],
        "output_tokens": over["output_tokens"],
        "total_tokens": over["total_tokens"],
        "average_latency_ms": over["average_latency_ms"],
        "charges_by_currency": over["developer_charges_by_currency"],
        "models": [
            {
                "model_name": row["group_key"],
                "requests": row["requests"],
                "failed_requests": row["failed_requests"],
                "success_rate": row["success_rate"],
                "total_tokens": row["total_tokens"],
                "average_latency_ms": row["average_latency_ms"],
                "charges_by_currency": row["developer_charges_by_currency"],
            }
            for row in models
        ],
        "daily": daily_series(session, tenant_id=tenant_id, start=start, end=end),
        "errors_by_type": errors["by_error_type"][:8],
        "recent_requests": recent_requests(session, tenant_id=tenant_id),
    }
