"""Usage analytics tests (isolated SQLite; provider transports mocked)."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.main import app
from app.models import ApiRequest, UsageRecord, User, UserRole
from app.services import analytics as analytics_service
from app.services import wallet as wallet_service
from app.services.pricing import (
    calculate_provider_cost,
    configure_model_price,
)
from tests.auth_helpers import auth_header, login, register
from tests.factories import (
    create_api_key,
    create_model,
    create_provider,
    create_tenant,
    create_user,
)

BASE = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _request(
    db_session: Session,
    tenant,
    api_key,
    *,
    request_id: str,
    provider_name: str,
    model_name: str,
    status_code: int,
    stream_status: str | None = None,
    billing_status: str | None = "settled",
    latency_ms: int = 100,
    error_type: str | None = None,
    currency: str | None = "INR",
    developer_charge: Decimal | None = None,
    days_offset: int = 0,
) -> ApiRequest:
    row = ApiRequest(
        tenant_id=tenant.id,
        api_key_id=api_key.id,
        user_id=None,
        request_id=request_id,
        requested_model=model_name,
        served_model=model_name if status_code == 200 else None,
        model_name=model_name,
        provider_name=provider_name,
        status_code=status_code,
        latency_ms=latency_ms,
        error_type=error_type,
        stream_status=stream_status,
        billing_status=billing_status,
        developer_charge=developer_charge,
        currency=currency,
        pricing_version=1 if developer_charge is not None else None,
    )
    row.created_at = BASE + timedelta(days=days_offset)
    db_session.add(row)
    db_session.flush()
    return row


def _usage(
    db_session: Session,
    tenant,
    api_key,
    *,
    request_id: str,
    provider_name: str,
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    total_cost: Decimal,
    provider_total_cost: Decimal | None,
    currency: str = "INR",
) -> UsageRecord:
    record = UsageRecord(
        tenant_id=tenant.id,
        api_key_id=api_key.id,
        provider_id=None,
        model_id=None,
        provider_name=provider_name,
        model_name=model_name,
        request_id=request_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        input_cost=total_cost / 2,
        output_cost=total_cost / 2,
        total_cost=total_cost,
        provider_input_cost=None,
        provider_output_cost=None,
        provider_total_cost=provider_total_cost,
        currency=currency,
        pricing_version=1,
    )
    db_session.add(record)
    db_session.flush()
    return record


def _seed_dataset(db_session: Session):
    tenant_a = create_tenant(db_session)
    user_a = create_user(db_session, tenant_a)
    key_a = create_api_key(db_session, tenant_a)
    tenant_b = create_tenant(db_session)
    user_b = create_user(db_session, tenant_b)
    key_b = create_api_key(db_session, tenant_b)
    db_session.commit()

    _request(db_session, tenant_a, key_a, request_id="req-a1",
             provider_name="top_billing", model_name="tb-x", status_code=200,
             latency_ms=100, developer_charge=Decimal("2.5"))
    _usage(db_session, tenant_a, key_a, request_id="req-a1",
           provider_name="top_billing", model_name="tb-x",
           input_tokens=100, output_tokens=50, total_cost=Decimal("2.5"),
           provider_total_cost=Decimal("1.0"))
    _request(db_session, tenant_a, key_a, request_id="req-a2",
             provider_name="top_billing", model_name="tb-x", status_code=200,
             stream_status="completed", latency_ms=200,
             developer_charge=Decimal("1.5"))
    _usage(db_session, tenant_a, key_a, request_id="req-a2",
           provider_name="top_billing", model_name="tb-x",
           input_tokens=50, output_tokens=50, total_cost=Decimal("1.5"),
           provider_total_cost=Decimal("0.5"))
    _request(db_session, tenant_a, key_a, request_id="req-a3",
             provider_name="top_billing", model_name="tb-x", status_code=502,
             billing_status="reconciliation_required", latency_ms=3000,
             error_type="ProviderTimeoutError", developer_charge=None)
    _request(db_session, tenant_a, key_a, request_id="req-a4",
             provider_name="gemini", model_name="gemini-2.5-flash", status_code=200,
             stream_status="interrupted", billing_status="reconciliation_required",
             latency_ms=5000)
    _request(db_session, tenant_a, key_a, request_id="req-a5",
             provider_name="gemini", model_name="gemini-2.5-flash", status_code=200,
             latency_ms=100, currency="USD", developer_charge=Decimal("3.0"))
    _usage(db_session, tenant_a, key_a, request_id="req-a5",
           provider_name="gemini", model_name="gemini-2.5-flash",
           input_tokens=10, output_tokens=10, total_cost=Decimal("3.0"),
           provider_total_cost=None, currency="USD")
    _request(db_session, tenant_b, key_b, request_id="req-b1",
             provider_name="top_billing", model_name="tb-x", status_code=200,
             latency_ms=100, developer_charge=Decimal("9.0"))
    _usage(db_session, tenant_b, key_b, request_id="req-b1",
           provider_name="top_billing", model_name="tb-x",
           input_tokens=999, output_tokens=1, total_cost=Decimal("9.0"),
           provider_total_cost=Decimal("4.0"))
    db_session.commit()
    return tenant_a, tenant_b


def _admin_token(client: TestClient, db_session: Session) -> str:
    assert register(client, email="admin@example.com", tenant_name="Admin T").status_code == 201
    token = login(client, email="admin@example.com")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


# ---------------------------------------------------------------------------
# Service-level aggregations
# ---------------------------------------------------------------------------


def test_overview_counts_rates_tokens_and_currencies(db_session: Session) -> None:
    tenant_a, _tenant_b = _seed_dataset(db_session)

    data = analytics_service.overview(db_session)
    assert data["total_requests"] == 6
    assert data["successful_requests"] == 4
    assert data["failed_requests"] == 1
    assert data["interrupted_requests"] == 1
    assert data["streaming_requests"] == 2
    assert data["non_streaming_requests"] == 4
    assert data["success_rate"] == pytest.approx(4 / 6)
    assert data["failure_rate"] == pytest.approx(1 / 6)
    assert data["input_tokens"] == 1159
    assert data["output_tokens"] == 111
    assert data["total_tokens"] == 1270

    charges = {row["currency"]: row["total"] for row in data["developer_charges_by_currency"]}
    assert charges == {"INR": Decimal("13.0"), "USD": Decimal("3.0")}  # never combined
    provider_costs = {row["currency"]: row["total"] for row in data["provider_costs_by_currency"]}
    assert provider_costs == {"INR": Decimal("5.5")}
    margin = {row["currency"]: row["total"] for row in data["margin_by_currency"]}
    assert margin == {"INR": Decimal("7.5")}  # USD excluded: provider cost unknown

    assert data["requests_without_usage"] == 2
    assert data["usage_without_developer_cost"] == 0
    assert data["provider_cost_unknown_count"] == 1

    scoped = analytics_service.overview(db_session, tenant_id=tenant_a.id)
    assert scoped["total_requests"] == 5
    assert scoped["input_tokens"] == 160


def test_overview_empty_dataset_is_safe(db_session: Session) -> None:
    data = analytics_service.overview(db_session)
    assert data["total_requests"] == 0
    assert data["success_rate"] is None
    assert data["failure_rate"] is None
    assert data["average_latency_ms"] is None
    assert data["developer_charges_by_currency"] == []
    assert data["margin_by_currency"] == []


def test_usage_breakdown_groups_by_provider_model_currency(
    db_session: Session,
) -> None:
    tenant_a, _tenant_b = _seed_dataset(db_session)

    rows = analytics_service.usage_breakdown(db_session, tenant_id=tenant_a.id)
    by_key = {(r["provider_name"], r["model_name"], r["currency"]): r for r in rows}
    tb_inr = by_key[("top_billing", "tb-x", "INR")]
    assert tb_inr["requests"] == 2
    assert tb_inr["input_tokens"] == 150
    assert tb_inr["developer_charges"] == Decimal("4.0")
    assert tb_inr["provider_costs"] == Decimal("1.5")
    gem_usd = by_key[("gemini", "gemini-2.5-flash", "USD")]
    assert gem_usd["provider_costs"] is None
    assert gem_usd["provider_cost_unknown_count"] == 1

    page1 = analytics_service.usage_breakdown(db_session, tenant_id=tenant_a.id, limit=1, offset=0)
    page2 = analytics_service.usage_breakdown(db_session, tenant_id=tenant_a.id, limit=1, offset=1)
    assert len(page1) == len(page2) == 1
    assert page1[0]["model_name"] != page2[0]["model_name"] or page1[0]["currency"] != page2[0]["currency"]


def test_latency_stats(db_session: Session) -> None:
    tenant_a, _tenant_b = _seed_dataset(db_session)
    stats = analytics_service.latency_stats(db_session, tenant_id=tenant_a.id)
    assert stats["count"] == 5
    assert stats["average_ms"] == pytest.approx(1680.0)
    assert stats["median_ms"] == 200.0
    assert stats["p95_ms"] == 5000.0
    assert {r["provider_name"] for r in stats["by_provider"]} == {"top_billing", "gemini"}
    assert {r["model_name"] for r in stats["by_model"]} == {"tb-x", "gemini-2.5-flash"}


def test_error_stats(db_session: Session) -> None:
    _seed_dataset(db_session)
    stats = analytics_service.error_stats(db_session)
    assert stats["total_requests"] == 6
    assert stats["timeout_count"] == 1
    assert stats["timeout_rate"] == pytest.approx(1 / 6)
    assert stats["by_error_type"] == [{"error_type": "ProviderTimeoutError", "count": 1}]
    assert {r["status_code"]: r["count"] for r in stats["by_status_code"]} == {200: 5, 502: 1}


def test_date_range_validation(db_session: Session) -> None:
    with pytest.raises(ValueError):
        analytics_service.overview(
            db_session, start=BASE + timedelta(days=5), end=BASE
        )
    with pytest.raises(ValueError):
        analytics_service.overview(
            db_session, start=BASE, end=BASE + timedelta(days=400)
        )


# ---------------------------------------------------------------------------
# API authorization and filters
# ---------------------------------------------------------------------------


def test_analytics_endpoints_require_super_admin(
    client: TestClient, db_session: Session
) -> None:
    _seed_dataset(db_session)
    assert client.get("/admin/analytics/overview").status_code == 401

    assert register(client, email="dev@example.com", tenant_name="Dev T").status_code == 201
    dev_token = login(client, email="dev@example.com")
    response = client.get(
        "/admin/analytics/overview", headers=auth_header(dev_token)
    )
    assert response.status_code == 403

    module = client.get(
        "/admin/analytics/overview", headers={"Authorization": "Bearer aig_live_deadbeef_x"}
    )
    assert module.status_code == 401


def test_analytics_api_overview_and_tenant_filter(
    client: TestClient, db_session: Session
) -> None:
    tenant_a, _tenant_b = _seed_dataset(db_session)
    token = _admin_token(client, db_session)

    response = client.get("/admin/analytics/overview", headers=auth_header(token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_requests"] == 6
    assert {row["currency"] for row in body["developer_charges_by_currency"]} == {"INR", "USD"}
    assert "api_key" not in response.text.lower()

    scoped = client.get(
        f"/admin/analytics/overview?tenant_id={tenant_a.id}",
        headers=auth_header(token),
    )
    assert scoped.status_code == 200
    assert scoped.json()["total_requests"] == 5

    bad_range = client.get(
        "/admin/analytics/overview?start=2026-12-10T00:00:00Z&end=2026-12-01T00:00:00Z",
        headers=auth_header(token),
    )
    assert bad_range.status_code == 422

    providers = client.get("/admin/analytics/providers", headers=auth_header(token))
    assert providers.status_code == 200
    assert {row["provider_name"] for row in providers.json()} == {"top_billing", "gemini"}

    latency = client.get("/admin/analytics/latency", headers=auth_header(token))
    assert latency.status_code == 200
    assert latency.json()["count"] == 6


# ---------------------------------------------------------------------------
# Provider-cost recording (gateway) and calculation units
# ---------------------------------------------------------------------------


def test_calculate_provider_cost_unknown_rates() -> None:
    from collections import namedtuple

    price = namedtuple(
        "P",
        ["provider_input_cost_per_million", "provider_output_cost_per_million"],
    )(Decimal("5"), None)
    in_cost, out_cost, total = calculate_provider_cost(
        price, input_tokens=1000, output_tokens=1000
    )
    assert in_cost == Decimal("0.005000")
    assert out_cost is None
    assert total is None  # unknown total, never invented


def test_gateway_records_provider_cost_separately(
    client: TestClient, db_session: Session
) -> None:
    provider = create_provider(db_session, name="TB Analytics", provider_type="top_billing")
    model = create_model(db_session, provider, model_name="tb-model-a")
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
        provider_input_cost_per_million=Decimal("5"),
        provider_output_cost_per_million=Decimal("10"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-x",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "tb-model-a",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "OK"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 5,
                    "total_tokens": 17,
                    "prompt_tokens_details": {"cached_tokens": 3},
                },
            },
            headers={"x-request-id": "tb_req_analytics"},
        )

    tb_client = TopBillingClient(
        api_key="tb_test_key_not_real",
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_top_billing_client] = lambda: tb_client
    try:
        assert register(client, email="owner@example.com", tenant_name="Owner T").status_code == 201
        token = login(client, email="owner@example.com")
        session = client.db_session  # type: ignore[attr-defined]
        tenant_id = session.scalar(
            select(User.tenant_id).where(User.email == "owner@example.com")
        )
        wallet_service.credit(
            session,
            tenant_id=tenant_id,
            amount=Decimal("100"),
            reason="test funding",
            operation_id=f"fund-{tenant_id}",
        )
        key_response = client.post(
            "/api-keys",
            json={"name": "k", "scopes": ["gateway:invoke"]},
            headers=auth_header(token),
        )
        assert key_response.status_code == 201, key_response.text
        raw_key = key_response.json()["api_key"]

        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "tb-model-a",
                "messages": [{"role": "user", "content": "Say OK."}],
                "max_completion_tokens": 16,
            },
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert response.status_code == 200, response.text
        db_session.expire_all()
        usage = db_session.scalar(select(UsageRecord))
        assert usage is not None
        # Developer: 12*10 + 5*20 = 220 -> 0.000220. Provider: 12*5 + 5*10 = 110 -> 0.000110.
        assert usage.total_cost == Decimal("0.000220")
        assert usage.provider_total_cost == Decimal("0.000110")
        assert usage.provider_input_cost == Decimal("0.000060")
        assert usage.provider_output_cost == Decimal("0.000050")
    finally:
        app.dependency_overrides.pop(get_top_billing_client, None)
