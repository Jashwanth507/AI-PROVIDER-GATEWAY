"""Wallet read endpoints accept the dashboard JWT as well as API keys."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Tenant, User, Wallet
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_wallet


def _tenant_for(session: Session, email: str) -> Tenant:
    user = session.scalar(select(User).where(User.email == email))
    return session.get(Tenant, user.tenant_id)


def _ensure_wallet(session: Session, tenant: Tenant) -> Wallet:
    wallet = session.scalar(select(Wallet).where(Wallet.tenant_id == tenant.id))
    return wallet or create_wallet(session, tenant)


def test_wallet_reads_accept_dashboard_jwt(client: TestClient, db_session: Session) -> None:
    assert register(client, email="jwt-wallet@example.com", tenant_name="JWT Wallet").status_code == 201
    token = login(client, email="jwt-wallet@example.com")
    _ensure_wallet(db_session, _tenant_for(db_session, "jwt-wallet@example.com"))
    db_session.commit()

    for path in ("/v1/wallet", "/v1/wallet/transactions", "/v1/wallet/reservations"):
        response = client.get(path, headers=auth_header(token))
        assert response.status_code == 200, (path, response.text)

    wallet = client.get("/v1/wallet", headers=auth_header(token)).json()
    assert wallet["currency"] == "INR"
    assert "balance" in wallet and "reserved_balance" in wallet


def test_wallet_reads_accept_api_key_too(client: TestClient, db_session: Session) -> None:
    assert register(client, email="key-wallet@example.com", tenant_name="Key Wallet").status_code == 201
    _ensure_wallet(db_session, _tenant_for(db_session, "key-wallet@example.com"))
    db_session.commit()

    jwt = login(client, email="key-wallet@example.com")
    created = client.post(
        "/api-keys",
        json={"name": "wallet-read", "scopes": ["models:read", "gateway:invoke"]},
        headers=auth_header(jwt),
    )
    assert created.status_code == 201, created.text
    plaintext = created.json()["api_key"]
    response = client.get("/v1/wallet", headers=auth_header(plaintext))
    assert response.status_code == 200, response.text


def test_wallet_reads_reject_garbage_token(client: TestClient) -> None:
    response = client.get("/v1/wallet", headers=auth_header("not-a-real-token"))
    assert response.status_code == 401
