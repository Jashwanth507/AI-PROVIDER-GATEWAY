import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password
from app.models import ApiKey, Tenant, User, UserRole, UserStatus
from app.security.api_keys import hash_api_key
from tests.auth_helpers import DEFAULT_PASSWORD, auth_header, login, register


def _create_key(
    client: TestClient, token: str, **overrides
) -> dict:
    payload = {
        "name": "CI key",
        "scopes": ["models:read", "gateway:invoke"],
    }
    payload.update(overrides)
    response = client.post(
        "/api-keys", json=payload, headers=auth_header(token)
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_api_key_returns_secret_once(
    client: TestClient, db_session: Session
) -> None:
    register(client)
    token = login(client)

    created = _create_key(client, token)
    full_key = created["api_key"]

    assert full_key.startswith("aig_live_")
    assert created["key_prefix"] in full_key
    assert created["scopes"] == ["models:read", "gateway:invoke"]
    assert created["is_active"] is True
    assert created["revoked_at"] is None

    listed = client.get("/api-keys", headers=auth_header(token))
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert "api_key" not in items[0]
    assert "key_hash" not in items[0]
    assert full_key not in listed.text

    stored = db_session.scalar(select(ApiKey))
    assert stored is not None
    assert stored.key_hash == hash_api_key(full_key)
    assert stored.key_hash != full_key
    assert stored.key_prefix in full_key


def test_api_key_endpoints_require_authentication(client: TestClient) -> None:
    assert client.post("/api-keys", json={"name": "x"}).status_code == 401
    assert client.get("/api-keys").status_code == 401
    assert client.delete(f"/api-keys/{uuid.uuid4()}").status_code == 401


def test_create_api_key_rejects_unknown_scope(client: TestClient) -> None:
    register(client)
    token = login(client)

    response = client.post(
        "/api-keys",
        json={"name": "bad", "scopes": ["admin:everything"]},
        headers=auth_header(token),
    )

    assert response.status_code == 422


def test_create_api_key_rejects_past_expiry(client: TestClient) -> None:
    register(client)
    token = login(client)

    response = client.post(
        "/api-keys",
        json={"name": "expired", "expires_at": "2000-01-01T00:00:00Z"},
        headers=auth_header(token),
    )

    assert response.status_code == 422


def test_api_key_listing_is_tenant_scoped(client: TestClient) -> None:
    register(client, email="a@example.com", tenant_name="Tenant A")
    token_a = login(client, email="a@example.com")
    register(client, email="b@example.com", tenant_name="Tenant B")
    token_b = login(client, email="b@example.com")

    _create_key(client, token_a, name="A key")
    _create_key(client, token_b, name="B key")

    keys_a = client.get("/api-keys", headers=auth_header(token_a)).json()
    keys_b = client.get("/api-keys", headers=auth_header(token_b)).json()

    assert [key["name"] for key in keys_a] == ["A key"]
    assert [key["name"] for key in keys_b] == ["B key"]


def test_revoke_api_key_is_a_soft_delete(
    client: TestClient, db_session: Session
) -> None:
    register(client)
    token = login(client)
    created = _create_key(client, token)

    response = client.delete(
        f"/api-keys/{created['id']}", headers=auth_header(token)
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["revoked_at"] is not None
    assert body["is_active"] is False

    stored = db_session.get(ApiKey, uuid.UUID(created["id"]))
    assert stored is not None
    assert stored.revoked_at is not None


def test_cross_tenant_revocation_is_not_possible(client: TestClient) -> None:
    register(client, email="a@example.com", tenant_name="Tenant A")
    token_a = login(client, email="a@example.com")
    register(client, email="b@example.com", tenant_name="Tenant B")
    token_b = login(client, email="b@example.com")

    key_a = _create_key(client, token_a, name="A key")

    response = client.delete(
        f"/api-keys/{key_a['id']}", headers=auth_header(token_b)
    )

    assert response.status_code == 404
    keys_a = client.get("/api-keys", headers=auth_header(token_a)).json()
    assert keys_a[0]["is_active"] is True
    assert keys_a[0]["revoked_at"] is None


def test_developer_cannot_see_or_revoke_another_users_key(
    client: TestClient, db_session: Session
) -> None:
    register(client)
    owner_token = login(client)
    owner_key = _create_key(client, owner_token, name="owner key")

    tenant = db_session.scalar(select(Tenant))
    assert tenant is not None
    developer = User(
        tenant_id=tenant.id,
        email="dev@example.com",
        full_name="Developer",
        password_hash=hash_password(DEFAULT_PASSWORD),
        role=UserRole.DEVELOPER,
        status=UserStatus.ACTIVE,
    )
    db_session.add(developer)
    db_session.commit()

    developer_token = login(client, email="dev@example.com")

    assert client.get("/api-keys", headers=auth_header(developer_token)).json() == []

    response = client.delete(
        f"/api-keys/{owner_key['id']}", headers=auth_header(developer_token)
    )
    assert response.status_code == 403
