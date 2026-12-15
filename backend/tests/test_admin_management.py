"""Tests for the super-admin management APIs and new auth endpoints."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, User, UserRole
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_model, create_provider, create_tenant, create_wallet


def _admin_token(client: TestClient, db_session: Session) -> str:
    assert register(client, email="admin-mgmt@example.com", tenant_name="Admin Mgmt").status_code == 201
    token = login(client, email="admin-mgmt@example.com")
    user = db_session.scalar(select(User).where(User.email == "admin-mgmt@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


def _developer_token(client: TestClient) -> str:
    assert register(client, email="dev-mgmt@example.com", tenant_name="Dev Mgmt").status_code == 201
    return login(client, email="dev-mgmt@example.com")


def test_admin_endpoints_require_super_admin(client: TestClient) -> None:
    token = _developer_token(client)
    for path in ("/admin/users", "/admin/tenants", "/admin/routing", "/admin/audit-logs"):
        response = client.get(path, headers=auth_header(token))
        assert response.status_code == 403, (path, response.text)


def test_admin_users_list_and_search(client: TestClient, db_session: Session) -> None:
    token = _admin_token(client, db_session)
    _developer_token(client)

    response = client.get("/admin/users", headers=auth_header(token))
    assert response.status_code == 200, response.text
    emails = {row["email"] for row in response.json()}
    assert {"admin-mgmt@example.com", "dev-mgmt@example.com"} <= emails
    assert all("password" not in row for row in response.json())

    filtered = client.get("/admin/users?search=dev-mgmt", headers=auth_header(token))
    assert filtered.status_code == 200
    assert [row["email"] for row in filtered.json()] == ["dev-mgmt@example.com"]


def test_admin_tenants_list_detail_suspend_and_audit(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    other = create_tenant(db_session, name="Suspendable", slug="suspendable")
    wallet = create_wallet(db_session, other)
    db_session.commit()

    listing = client.get("/admin/tenants?search=suspendable", headers=auth_header(token))
    assert listing.status_code == 200
    assert [row["slug"] for row in listing.json()] == ["suspendable"]
    tenant_id = listing.json()[0]["id"]

    detail = client.get(f"/admin/tenants/{tenant_id}", headers=auth_header(token))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["wallet"]["id"] == str(wallet.id)
    assert body["usage"]["total_requests"] == 0

    suspended = client.patch(
        f"/admin/tenants/{tenant_id}",
        json={"status": "suspended"},
        headers=auth_header(token),
    )
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["status"] == "suspended"

    audit = client.get("/admin/audit-logs?action=tenant.suspend", headers=auth_header(token))
    assert audit.status_code == 200
    rows = audit.json()
    assert len(rows) == 1
    assert rows[0]["target_id"] == tenant_id
    assert rows[0]["before"] == {"status": "active"}
    assert rows[0]["after"] == {"status": "suspended"}
    assert rows[0]["actor_email"] == "admin-mgmt@example.com"

    reactivated = client.patch(
        f"/admin/tenants/{tenant_id}",
        json={"status": "active"},
        headers=auth_header(token),
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["status"] == "active"


def test_routing_overview_and_update_with_audit(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    provider = create_provider(db_session, name="Routing Provider", provider_type="mock")
    model = create_model(db_session, provider, model_name="routing-model")
    db_session.commit()

    overview = client.get("/admin/routing", headers=auth_header(token))
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["default_strategy"] == "priority"
    assert body["enabled"] is True
    entry = next(row for row in body["models"] if row["model_name"] == "routing-model")
    assert entry["preview_provider_id"] == str(provider.id)

    updated = client.put(
        "/admin/routing",
        json={
            "default_strategy": "cheapest",
            "enabled": True,
            "provider_order": {"routing-model": [str(provider.id)]},
        },
        headers=auth_header(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["default_strategy"] == "cheapest"

    audit = client.get("/admin/audit-logs?action=routing.update", headers=auth_header(token))
    assert audit.status_code == 200
    assert len(audit.json()) == 1
    assert audit.json()[0]["after"]["default_strategy"] == "cheapest"

    invalid = client.put(
        "/admin/routing",
        json={
            "default_strategy": "priority",
            "enabled": True,
            "provider_order": {"routing-model": ["00000000-0000-0000-0000-000000000000"]},
        },
        headers=auth_header(token),
    )
    assert invalid.status_code == 422


def test_wallet_credit_and_pricing_write_audit_rows(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    tenant = create_tenant(db_session, name="Audit Wallet", slug="audit-wallet")
    create_wallet(db_session, tenant)
    provider = create_provider(db_session, name="Audit Provider", provider_type="mock")
    model = create_model(db_session, provider, model_name="audit-model")
    db_session.commit()

    credit = client.post(
        f"/admin/wallets/{tenant.id}/credits",
        json={"amount": "25", "reason": "test credit", "operation_id": "test:credit:1"},
        headers=auth_header(token),
    )
    assert credit.status_code == 201, credit.text
    price = client.post(
        "/admin/pricing",
        json={
            "model_id": str(model.id),
            "input_price_per_million": "10",
            "output_price_per_million": "30",
        },
        headers=auth_header(token),
    )
    assert price.status_code == 201, price.text

    actions = {
        row["action"]
        for row in client.get("/admin/audit-logs", headers=auth_header(token)).json()
    }
    assert {"wallet.credit", "pricing.configure"} <= actions

    filtered = client.get(
        f"/admin/audit-logs?target_type=wallet&target_id={tenant.id}",
        headers=auth_header(token),
    )
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["after"]["amount"] == "25"


def test_audit_logs_are_filterable_by_actor(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    tenant = create_tenant(db_session, name="Filter Wallet", slug="filter-wallet")
    create_wallet(db_session, tenant)
    db_session.commit()
    client.post(
        f"/admin/wallets/{tenant.id}/credits",
        json={"amount": "5", "reason": "filter test", "operation_id": "test:filter:1"},
        headers=auth_header(token),
    )
    response = client.get("/admin/audit-logs?actor=admin-mgmt", headers=auth_header(token))
    assert response.status_code == 200
    assert len(response.json()) >= 1
    assert all("admin-mgmt" in row["actor_email"] for row in response.json())


def test_profile_update_and_password_change(client: TestClient, db_session: Session) -> None:
    assert register(client, email="profile@example.com", tenant_name="Profile T").status_code == 201
    token = login(client, email="profile@example.com")

    updated = client.patch(
        "/auth/me", json={"name": "New Display Name"}, headers=auth_header(token)
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["full_name"] == "New Display Name"

    wrong = client.post(
        "/auth/change-password",
        json={"current_password": "wrong-password", "new_password": "NewCorrectHorse123"},
        headers=auth_header(token),
    )
    assert wrong.status_code == 400

    same = client.post(
        "/auth/change-password",
        json={"current_password": "CorrectHorse123", "new_password": "CorrectHorse123"},
        headers=auth_header(token),
    )
    assert same.status_code == 400

    changed = client.post(
        "/auth/change-password",
        json={"current_password": "CorrectHorse123", "new_password": "NewCorrectHorse123"},
        headers=auth_header(token),
    )
    assert changed.status_code == 200, changed.text

    assert login(client, email="profile@example.com", password="NewCorrectHorse123")
    old = client.post(
        "/auth/login",
        json={"email": "profile@example.com", "password": "CorrectHorse123"},
    )
    assert old.status_code == 401


def test_provider_balance_uses_top_billing_usage(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    from app.integrations.top_billing.dependency import get_top_billing_client
    from app.main import app

    class StubTB:
        async def get_usage(self):
            return {"balance": {"available": 123.45, "reserved": 6.5}}

    app.dependency_overrides[get_top_billing_client] = lambda: StubTB()
    try:
        response = client.get("/admin/provider-balance", headers=auth_header(token))
    finally:
        app.dependency_overrides.pop(get_top_billing_client, None)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["estimated"] is False
    assert float(body["balance"]) == 123.45
    assert float(body["reserved"]) == 6.5
    assert body["low_balance"] is False
    assert "margin" in body and "provider_cost" in body and "user_revenue" in body


def test_provider_balance_estimated_fallback(
    client: TestClient, db_session: Session
) -> None:
    token = _admin_token(client, db_session)
    from app.integrations.top_billing.dependency import get_top_billing_client
    from app.main import app

    class FailingTB:
        async def get_usage(self):
            raise RuntimeError("provider down")

    app.dependency_overrides[get_top_billing_client] = lambda: FailingTB()
    try:
        response = client.get("/admin/provider-balance", headers=auth_header(token))
    finally:
        app.dependency_overrides.pop(get_top_billing_client, None)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["estimated"] is True
    assert body["starting_credit"] is not None
    assert body["low_balance"] is (
        float(body["balance"]) < float(body["low_balance_threshold"])
    )
