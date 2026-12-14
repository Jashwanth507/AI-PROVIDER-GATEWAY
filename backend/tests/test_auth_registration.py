from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import verify_password
from app.models import Tenant, User, UserRole
from tests.auth_helpers import DEFAULT_PASSWORD, register


def test_register_creates_tenant_and_owner(
    client: TestClient, db_session: Session
) -> None:
    response = register(client, email="Owner@Example.COM", tenant_name="Acme Corp")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "owner@example.com"
    assert body["role"] == UserRole.TENANT_ADMIN.value
    assert body["status"] == "active"
    assert body["tenant"]["name"] == "Acme Corp"
    assert body["tenant"]["slug"] == "acme-corp"
    assert "password" not in body
    assert "password_hash" not in body

    user = db_session.scalar(select(User))
    tenant = db_session.scalar(select(Tenant))
    assert user is not None and tenant is not None
    assert user.tenant_id == tenant.id
    assert user.password_hash is not None
    assert user.password_hash != DEFAULT_PASSWORD
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(DEFAULT_PASSWORD, user.password_hash)


def test_register_normalizes_email(
    client: TestClient, db_session: Session
) -> None:
    response = register(client, email="MiXeD@Example.Com")

    assert response.status_code == 201, response.text
    assert db_session.scalar(select(User)).email == "mixed@example.com"


def test_duplicate_email_registration_is_rejected(client: TestClient) -> None:
    assert register(client, email="dup@example.com").status_code == 201

    response = register(client, email="DUP@example.com", tenant_name="Other Corp")

    assert response.status_code == 409
    assert response.json()["detail"] == "An account with this email already exists"


def test_registration_validates_email_and_password(client: TestClient) -> None:
    assert register(client, email="not-an-email").status_code == 422
    assert register(client, password="short1").status_code == 422
    assert register(client, password="alllettersonly").status_code == 422
    assert register(client, password="1234567890").status_code == 422


def test_duplicate_tenant_names_get_distinct_slugs(client: TestClient) -> None:
    first = register(client, email="a@example.com", tenant_name="Acme")
    second = register(client, email="b@example.com", tenant_name="Acme")

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["tenant"]["slug"] != second.json()["tenant"]["slug"]


def test_client_cannot_choose_role_or_tenant(
    client: TestClient, db_session: Session
) -> None:
    forged_tenant_id = "00000000-0000-0000-0000-000000000001"
    response = client.post(
        "/auth/register",
        json={
            "name": "Owner",
            "email": "owner@example.com",
            "password": DEFAULT_PASSWORD,
            "tenant_name": "Acme",
            "role": "super_admin",
            "tenant_id": forged_tenant_id,
        },
    )

    assert response.status_code == 201, response.text
    user = db_session.scalar(select(User))
    tenant = db_session.scalar(select(Tenant))
    assert user.role == UserRole.TENANT_ADMIN
    assert str(user.tenant_id) == str(tenant.id)
    assert str(user.tenant_id) != forged_tenant_id
