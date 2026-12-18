"""Developer usage summary: tenant-scoped, no provider costs exposed."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiRequest, UsageRecord, User
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_api_key, create_model, create_provider


def _tenant_of(db_session: Session, email: str):
    return db_session.execute(select(User).where(User.email == email)).scalar_one().tenant_id


def _add_request(db_session, tenant_id, api_key, model, *, request_id, status_code=200,
                 charge="1.50", tokens=30, error_type=None, days_ago=0):
    created = datetime.now(timezone.utc) - timedelta(days=days_ago, minutes=1)
    db_session.add(
        ApiRequest(
            tenant_id=tenant_id,
            api_key_id=api_key.id,
            request_id=request_id,
            requested_model=model.model_name,
            served_model=model.model_name if status_code == 200 else None,
            model_name=model.model_name,
            provider_name="prov",
            status_code=status_code,
            latency_ms=120,
            error_type=error_type,
            developer_charge=Decimal(charge) if status_code == 200 else None,
            currency="INR" if status_code == 200 else None,
            created_at=created,
        )
    )
    if status_code == 200:
        db_session.add(
            UsageRecord(
                tenant_id=tenant_id,
                api_key_id=api_key.id,
                provider_id=model.provider_id,
                model_id=model.id,
                request_id=request_id,
                input_tokens=tokens - 10,
                output_tokens=10,
                total_tokens=tokens,
                input_cost=Decimal("0.5"),
                output_cost=Decimal("1.0"),
                total_cost=Decimal("1.5"),
                provider_total_cost=Decimal("0.9"),
                currency="INR",
                created_at=created,
            )
        )
    db_session.flush()


def _seed(client: TestClient, db_session: Session):
    assert register(client, email="a@example.com", tenant_name="A").status_code == 201
    assert register(client, email="b@example.com", tenant_name="B").status_code == 201
    tenant_a = _tenant_of(db_session, "a@example.com")
    tenant_b = _tenant_of(db_session, "b@example.com")
    provider = create_provider(db_session)
    model = create_model(db_session, provider)

    class _T:  # factories take a tenant object; only .id is used
        def __init__(self, tenant_id):
            self.id = tenant_id

    key_a = create_api_key(db_session, _T(tenant_a))
    key_b = create_api_key(db_session, _T(tenant_b))
    _add_request(db_session, tenant_a, key_a, model, request_id="gw_a1")
    _add_request(db_session, tenant_a, key_a, model, request_id="gw_a2", days_ago=2)
    _add_request(db_session, tenant_a, key_a, model, request_id="gw_a3", status_code=502,
                 error_type="provider_error")
    _add_request(db_session, tenant_b, key_b, model, request_id="gw_b1", charge="9.00")
    db_session.commit()
    return model


def test_summary_is_scoped_to_the_callers_tenant(client: TestClient, db_session: Session) -> None:
    model = _seed(client, db_session)
    token = login(client, email="a@example.com")

    response = client.get("/usage/summary?days=30", headers=auth_header(token))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_requests"] == 3
    assert body["successful_requests"] == 2
    assert body["failed_requests"] == 1
    assert body["total_tokens"] == 60
    assert body["charges_by_currency"] == [{"currency": "INR", "total": "3"}]
    assert {r["request_id"] for r in body["recent_requests"]} == {"gw_a1", "gw_a2", "gw_a3"}
    assert body["models"][0]["model_name"] == model.model_name
    assert body["models"][0]["requests"] == 3
    assert body["errors_by_type"] == [{"error_type": "provider_error", "count": 1}]
    assert sum(day["requests"] for day in body["daily"]) == 3
    assert len(body["daily"]) == 2


def _is_provider_cost(value) -> bool:
    try:
        return Decimal(str(value)) == Decimal("0.9")
    except (InvalidOperation, ValueError):
        return False


def test_summary_never_exposes_provider_costs_or_margin(client: TestClient, db_session: Session) -> None:
    _seed(client, db_session)
    token = login(client, email="a@example.com")
    response = client.get("/usage/summary", headers=auth_header(token))
    text = response.text
    assert "provider_cost" not in text
    assert "margin" not in text

    # The seeded provider cost (0.9) must not appear as any value. Compare
    # parsed values, not substrings: timestamps such as "10.967983" contain
    # the characters "0.9" and made a substring check flaky.
    def values(node):
        if isinstance(node, dict):
            for value in node.values():
                yield from values(value)
        elif isinstance(node, list):
            for item in node:
                yield from values(item)
        else:
            yield node

    leaked = [v for v in values(response.json()) if isinstance(v, (str, int, float)) and _is_provider_cost(v)]
    assert leaked == []


def test_summary_respects_the_days_window(client: TestClient, db_session: Session) -> None:
    _seed(client, db_session)
    token = login(client, email="a@example.com")
    body = client.get("/usage/summary?days=1", headers=auth_header(token)).json()
    assert body["total_requests"] == 2  # the 2-day-old request is outside the window


def test_summary_requires_authentication(client: TestClient) -> None:
    assert client.get("/usage/summary").status_code == 401


def test_summary_rejects_out_of_range_days(client: TestClient, db_session: Session) -> None:
    register(client, email="c@example.com")
    token = login(client, email="c@example.com")
    assert client.get("/usage/summary?days=0", headers=auth_header(token)).status_code == 422
    assert client.get("/usage/summary?days=91", headers=auth_header(token)).status_code == 422


def test_empty_workspace_returns_zeroes(client: TestClient, db_session: Session) -> None:
    register(client, email="d@example.com")
    token = login(client, email="d@example.com")
    body = client.get("/usage/summary", headers=auth_header(token)).json()
    assert body["total_requests"] == 0
    assert body["success_rate"] is None
    assert body["daily"] == [] and body["recent_requests"] == [] and body["models"] == []
