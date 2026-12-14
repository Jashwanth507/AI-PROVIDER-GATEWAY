from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.tokens import create_access_token
from app.core.config import settings
from app.models import User, UserStatus
from tests.auth_helpers import DEFAULT_PASSWORD, auth_header, login, register

GENERIC_ERROR = "Invalid email or password"


def _login_response(client: TestClient, email: str, password: str):
    return client.post(
        "/auth/login", json={"email": email, "password": password}
    )


def test_login_success_returns_jwt(client: TestClient) -> None:
    register(client)

    response = _login_response(client, "OWNER@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"].count(".") == 2
    assert body["expires_in"] == settings.access_token_expire_minutes * 60


def test_login_with_invalid_password_is_generic(client: TestClient) -> None:
    register(client)

    response = _login_response(client, "owner@example.com", "WrongPassword123")

    assert response.status_code == 401
    assert response.json()["detail"] == GENERIC_ERROR


def test_login_with_unknown_email_is_generic(client: TestClient) -> None:
    response = _login_response(client, "nobody@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 401
    assert response.json()["detail"] == GENERIC_ERROR


def test_me_requires_token(client: TestClient) -> None:
    assert client.get("/auth/me").status_code == 401


def test_me_returns_current_user(client: TestClient) -> None:
    register(client)
    token = login(client)

    response = client.get("/auth/me", headers=auth_header(token))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["email"] == "owner@example.com"
    assert body["tenant"]["slug"] == "acme-corp"


def test_me_rejects_tampered_token(client: TestClient) -> None:
    register(client)
    token = login(client)

    response = client.get("/auth/me", headers=auth_header(token + "x"))

    assert response.status_code == 401


def test_expired_jwt_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    register(client)
    user = db_session.scalar(select(User))
    assert user is not None

    token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        role=user.role.value,
        expires_delta=timedelta(minutes=-1),
    )

    response = client.get("/auth/me", headers=auth_header(token))

    assert response.status_code == 401


def test_inactive_user_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    register(client)
    token = login(client)
    user = db_session.scalar(select(User))
    user.status = UserStatus.DISABLED
    db_session.commit()

    assert _login_response(client, "owner@example.com", DEFAULT_PASSWORD).status_code == 401
    assert client.get("/auth/me", headers=auth_header(token)).status_code == 401


def test_login_fails_closed_without_jwt_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    register(client)
    monkeypatch.setattr(settings, "jwt_secret", SecretStr(""))

    response = _login_response(client, "owner@example.com", DEFAULT_PASSWORD)

    assert response.status_code == 503
