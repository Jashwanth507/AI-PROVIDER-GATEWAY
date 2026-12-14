"""Wallet and admin billing HTTP endpoint tests."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiRequest, Tenant, Transaction, User, UserRole, Wallet
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_api_key, create_model, create_provider, create_tenant, create_user


def _login(client: TestClient, *, email: str, tenant_name: str) -> str:
    assert register(client, email=email, tenant_name=tenant_name).status_code == 201
    return login(client, email=email)


def _developer_key(client: TestClient) -> str:
    token = _login(client, email="dev@example.com", tenant_name="Dev Tenant")
    response = client.post(
        "/api-keys",
        json={"name": "wallet key", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["api_key"]


def _super_admin_token(client: TestClient, db_session: Session) -> str:
    token = _login(client, email="admin@example.com", tenant_name="Admin Tenant")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


def _tenant_id(db_session: Session, slug: str) -> uuid.UUID:
    return db_session.scalar(select(Tenant.id).where(Tenant.slug == slug))


def test_wallet_requires_api_key(client: TestClient) -> None:
    assert client.get("/v1/wallet").status_code == 401


def test_new_tenant_wallet_is_zero_balance(client: TestClient) -> None:
    api_key = _developer_key(client)

    response = client.get(
        "/v1/wallet", headers={"Authorization": f"Bearer {api_key}"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["balance"] == "0"
    assert body["reserved_balance"] == "0"
    assert body["available_balance"] == "0"
    assert body["currency"] == "INR"
    assert body["status"] == "active"


def test_admin_credit_and_tenant_scoped_history(
    client: TestClient, db_session: Session
) -> None:
    api_key = _developer_key(client)
    admin = _super_admin_token(client, db_session)
    tenant_id = _tenant_id(db_session, "dev-tenant")

    credited = client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={"amount": "25.50", "reason": "initial funding", "operation_id": "credit-1"},
        headers=auth_header(admin),
    )
    assert credited.status_code == 201, credited.text

    wallet = client.get(
        "/v1/wallet", headers={"Authorization": f"Bearer {api_key}"}
    ).json()
    assert wallet["balance"] == "25.5"
    assert wallet["available_balance"] == "25.5"

    history = client.get(
        "/v1/wallet/transactions", headers={"Authorization": f"Bearer {api_key}"}
    ).json()
    assert len(history["data"]) == 1
    assert history["data"][0]["transaction_type"] == "credit"

    # Idempotent replay: same operation id must not credit twice.
    replay = client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={"amount": "25.50", "reason": "initial funding", "operation_id": "credit-1"},
        headers=auth_header(admin),
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == credited.json()["id"]
    assert db_session.scalar(
        select(Wallet.balance).where(Wallet.tenant_id == tenant_id)
    ) == Decimal("25.500000")


def test_developer_cannot_credit_or_adjust(
    client: TestClient, db_session: Session
) -> None:
    api_key = _developer_key(client)
    tenant_id = _tenant_id(db_session, "dev-tenant")

    with_api_key = client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={"amount": "10", "reason": "self credit", "operation_id": "x"},
        headers={"Authorization": f"Bearer {api_key}"},
    )
    assert with_api_key.status_code == 401

    tenant_admin_token = login(client, email="dev@example.com")
    forbidden = client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={"amount": "10", "reason": "self credit", "operation_id": "x"},
        headers=auth_header(tenant_admin_token),
    )
    assert forbidden.status_code == 403


def test_adjustment_requires_available_funds(
    client: TestClient, db_session: Session
) -> None:
    _developer_key(client)
    admin = _super_admin_token(client, db_session)
    tenant_id = _tenant_id(db_session, "dev-tenant")

    client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={"amount": "10", "reason": "funding", "operation_id": "c-1"},
        headers=auth_header(admin),
    )

    too_much = client.post(
        f"/admin/wallets/{tenant_id}/adjustments",
        json={"amount": "-11", "reason": "correction", "operation_id": "a-1"},
        headers=auth_header(admin),
    )
    assert too_much.status_code == 409

    ok = client.post(
        f"/admin/wallets/{tenant_id}/adjustments",
        json={"amount": "-5", "reason": "correction", "operation_id": "a-2"},
        headers=auth_header(admin),
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["transaction_type"] == "debit"


def test_pricing_is_admin_only_and_versioned(
    client: TestClient, db_session: Session
) -> None:
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name="priced-model")
    db_session.commit()
    admin = _super_admin_token(client, db_session)

    created = client.post(
        "/admin/pricing",
        json={
            "model_id": str(model.id),
            "input_price_per_million": "10",
            "output_price_per_million": "30",
        },
        headers=auth_header(admin),
    )
    assert created.status_code == 201, created.text
    assert created.json()["version"] == 1

    fetched = client.get(
        f"/admin/pricing/{model.id}", headers=auth_header(admin)
    )
    assert fetched.status_code == 200
    assert fetched.json()["output_price_per_million"] == "30"

    tenant_admin_token = _login(
        client, email="tenant@example.com", tenant_name="Tenant Admin Tenant"
    )
    forbidden = client.get(
        f"/admin/pricing/{model.id}", headers=auth_header(tenant_admin_token)
    )
    assert forbidden.status_code == 403


def test_reconciliation_listing(
    client: TestClient, db_session: Session
) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    db_session.add(
        ApiRequest(
            tenant_id=tenant.id,
            api_key_id=api_key.id,
            user_id=user.id,
            request_id="gw_reconcile_1",
            requested_model="model-a",
            status_code=200,
            latency_ms=10,
            billing_status="reconciliation_required",
        )
    )
    db_session.commit()
    admin = _super_admin_token(client, db_session)

    response = client.get(
        "/admin/billing/reconciliation", headers=auth_header(admin)
    )

    assert response.status_code == 200
    assert [item["request_id"] for item in response.json()] == ["gw_reconcile_1"]


def test_wallet_out_includes_id_and_ledger_totals(
    client: TestClient, db_session: Session
) -> None:
    from app.services import wallet as wallet_service

    api_key = _developer_key(client)
    admin = _super_admin_token(client, db_session)
    tenant_id = _tenant_id(db_session, "dev-tenant")

    credited = client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={
            "amount": "100",
            "reason": "Step 10 totals test credit",
            "operation_id": "step10-credit-1",
        },
        headers=auth_header(admin),
    )
    assert credited.status_code == 201, credited.text
    assert "admin@example.com" in credited.json()["description"]

    adjusted = client.post(
        f"/admin/wallets/{tenant_id}/adjustments",
        json={
            "amount": "-20",
            "reason": "Step 10 totals test debit",
            "operation_id": "step10-adjust-1",
        },
        headers=auth_header(admin),
    )
    assert adjusted.status_code == 201, adjusted.text

    wallet_row = db_session.scalar(
        select(Wallet).where(Wallet.tenant_id == tenant_id)
    )
    db_session.commit()

    body = client.get(
        "/v1/wallet", headers={"Authorization": f"Bearer {api_key}"}
    ).json()
    assert body["id"] == str(wallet_row.id)
    assert body["total_credited"] == "100"
    assert body["total_debited"] == "20"

    # A developer reservation is listed by the reservations endpoint only.
    wallet_service.reserve(
        db_session,
        tenant_id=tenant_id,
        amount=Decimal("5"),
        gateway_request_id="gw-step10-res-1",
    )
    reservations = client.get(
        "/v1/wallet/reservations", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert reservations.status_code == 200, reservations.text
    items = reservations.json()["data"]
    assert len(items) == 1
    assert items[0]["transaction_type"] == "reservation"
    assert items[0]["reference_id"] == "gw-step10-res-1"


def test_admin_list_wallets_and_ledger(
    client: TestClient, db_session: Session
) -> None:
    api_key = _developer_key(client)
    admin = _super_admin_token(client, db_session)
    tenant_id = _tenant_id(db_session, "dev-tenant")

    client.post(
        f"/admin/wallets/{tenant_id}/credits",
        json={
            "amount": "50",
            "reason": "Step 10 admin list test",
            "operation_id": "step10-credit-list-1",
        },
        headers=auth_header(admin),
    )

    listed = client.get("/admin/wallets", headers=auth_header(admin))
    assert listed.status_code == 200, listed.text
    assert any(item["tenant_id"] == str(tenant_id) for item in listed.json())

    ledger = client.get(
        f"/admin/wallets/{tenant_id}/transactions", headers=auth_header(admin)
    )
    assert ledger.status_code == 200
    assert ledger.json()["data"][0]["transaction_type"] == "credit"

    dev_token = _login(client, email="dev2@example.com", tenant_name="Dev Two")
    assert (
        client.get("/admin/wallets", headers=auth_header(dev_token)).status_code
        == 403
    )
    assert api_key  # developer key exists; JWT endpoints reject non-admins


def test_admin_adjustment_on_suspended_wallet_is_conflict(
    client: TestClient, db_session: Session
) -> None:
    from app.models.enums import WalletStatus

    _developer_key(client)
    admin = _super_admin_token(client, db_session)
    tenant_id = _tenant_id(db_session, "dev-tenant")
    wallet = db_session.scalar(select(Wallet).where(Wallet.tenant_id == tenant_id))
    wallet.status = WalletStatus.SUSPENDED
    db_session.commit()

    response = client.post(
        f"/admin/wallets/{tenant_id}/adjustments",
        json={
            "amount": "10",
            "reason": "Step 10 suspended wallet adjustment",
            "operation_id": "step10-suspended-1",
        },
        headers=auth_header(admin),
    )
    assert response.status_code == 409
