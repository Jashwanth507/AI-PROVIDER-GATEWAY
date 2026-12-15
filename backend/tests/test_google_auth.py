"""Google sign-in: ID-token verification and the /auth/google exchange."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import google as google_auth
from app.core.config import settings
from app.models import User
from tests.auth_helpers import auth_header, login, register


def _transport(payload: dict | None, status_code: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "oauth2.googleapis.com"
        if payload is None:
            return httpx.Response(status_code, json={"error": "invalid_token"})
        return httpx.Response(status_code, json=payload)

    return httpx.MockTransport(handler)


def _claims(**overrides: str) -> dict:
    claims = {
        "aud": settings.google_client_id,
        "iss": "https://accounts.google.com",
        "email": "google-user@example.com",
        "email_verified": "true",
        "exp": "9999999999",
    }
    claims.update(overrides)
    return claims


def test_google_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "")
    with pytest.raises(google_auth.GoogleNotConfigured):
        asyncio.run(google_auth.verify_google_credential("x" * 30, transport=_transport(_claims())))


def test_google_valid_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")
    payload = asyncio.run(
        google_auth.verify_google_credential(
            "x" * 30,
            transport=_transport(_claims(aud="test-client.apps.googleusercontent.com")),
        )
    )
    assert payload["email"] == "google-user@example.com"


def test_google_rejects_wrong_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")
    with pytest.raises(google_auth.GoogleAuthError):
        asyncio.run(google_auth.verify_google_credential("x" * 30, transport=_transport(_claims(aud="other"))))


def test_google_rejects_unverified_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")
    with pytest.raises(google_auth.GoogleAuthError):
        asyncio.run(
            google_auth.verify_google_credential(
                "x" * 30,
                transport=_transport(_claims(aud="test-client.apps.googleusercontent.com", email_verified="false")),
            )
        )


def test_google_rejects_bad_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")
    with pytest.raises(google_auth.GoogleAuthError):
        asyncio.run(
            google_auth.verify_google_credential(
                "x" * 30,
                transport=_transport(_claims(aud="test-client.apps.googleusercontent.com", iss="evil.example")),
            )
        )


def test_google_rejects_non_200(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")
    with pytest.raises(google_auth.GoogleAuthError):
        asyncio.run(google_auth.verify_google_credential("x" * 30, transport=_transport(None, status_code=400)))


def test_google_login_route_for_existing_user(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register(client, email="google-route@example.com", tenant_name="Google T").status_code == 201
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")

    async def fake_verify(credential: str) -> dict:
        assert credential
        return {"email": "google-route@example.com"}

    monkeypatch.setattr("app.api.routes.auth.verify_google_credential", fake_verify)
    response = client.post("/auth/google", json={"credential": "fake-google-credential-value"})
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    me = client.get("/auth/me", headers=auth_header(token))
    assert me.status_code == 200
    assert me.json()["email"] == "google-route@example.com"


def test_google_login_route_unknown_email(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")

    async def fake_verify(credential: str) -> dict:
        return {"email": "nobody@example.com"}

    monkeypatch.setattr("app.api.routes.auth.verify_google_credential", fake_verify)
    response = client.post("/auth/google", json={"credential": "fake-google-credential-value"})
    assert response.status_code == 401
    assert "register first" in response.json()["detail"]


def test_google_login_route_unconfigured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "google_client_id", "")
    response = client.post("/auth/google", json={"credential": "fake-google-credential-value"})
    assert response.status_code == 503
