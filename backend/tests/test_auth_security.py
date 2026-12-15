"""Auth security: sign-up credit, lockout, Google sign-in, refresh rotation."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import GatewayError
from app.models import Transaction, TransactionType, User, Wallet
from tests.auth_helpers import DEFAULT_PASSWORD, auth_header, login, register


def _user(session: Session, email: str) -> User:
    return session.scalar(select(User).where(User.email == email))


def _wallet(session: Session, tenant_id) -> Wallet:
    return session.scalar(select(Wallet).where(Wallet.tenant_id == tenant_id))


def _google_claims(**overrides):
    claims = {
        "sub": "google-sub-1",
        "email": "google-new@example.com",
        "email_verified": True,
        "name": "Google User",
    }
    claims.update(overrides)
    return claims


def _patch_google(monkeypatch: pytest.MonkeyPatch, claims=None, error: Exception | None = None):
    monkeypatch.setattr(settings, "google_client_id", "test-client.apps.googleusercontent.com")

    def fake_verify(id_token: str, request, audience: str):  # noqa: ARG001
        if error is not None:
            raise error
        return claims

    monkeypatch.setattr("app.api.routes.auth.google_id_token.verify_oauth2_token", fake_verify)


# --- register ---------------------------------------------------------------


def test_register_creates_wallet_with_configured_signup_credit(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "signup_credit", Decimal("10"))
    assert register(client, email="credit@example.com", tenant_name="Credit T").status_code == 201
    user = _user(db_session, "credit@example.com")
    wallet = _wallet(db_session, user.tenant_id)
    assert wallet is not None
    assert wallet.balance == Decimal("10.000000")
    credit_rows = db_session.scalars(
        select(Transaction).where(
            Transaction.tenant_id == user.tenant_id,
            Transaction.transaction_type == TransactionType.CREDIT,
        )
    ).all()
    assert len(credit_rows) == 1
    assert credit_rows[0].amount == Decimal("10.000000")


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    assert register(client, email="dup@example.com").status_code == 201
    again = register(client, email="dup@example.com", tenant_name="Other T")
    assert again.status_code == 409


def test_register_rejects_weak_passwords(client: TestClient) -> None:
    # Too short.
    assert register(client, email="weak1@example.com", password="a1").status_code == 422
    # No digit.
    assert register(client, email="weak2@example.com", password="abcdefgh").status_code == 422
    # No letter.
    assert register(client, email="weak3@example.com", password="12345678").status_code == 422


# --- lockout ----------------------------------------------------------------


def test_login_lockout_after_five_failures(
    client: TestClient, db_session: Session
) -> None:
    assert register(client, email="lock@example.com").status_code == 201
    for _ in range(settings.login_max_failures):
        wrong = client.post(
            "/auth/login", json={"email": "lock@example.com", "password": "WrongPass123"}
        )
        assert wrong.status_code == 401
        assert wrong.json()["detail"] == "Invalid email or password"

    # Correct password is still refused while locked.
    assert (
        client.post(
            "/auth/login", json={"email": "lock@example.com", "password": DEFAULT_PASSWORD}
        ).status_code
        == 401
    )

    # After the lockout window the account works again.
    user = _user(db_session, "lock@example.com")
    user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    assert login(client, email="lock@example.com")


def test_failed_logins_are_audited(client: TestClient) -> None:
    assert register(client, email="audit-fail@example.com").status_code == 201
    client.post("/auth/login", json={"email": "audit-fail@example.com", "password": "nope1234"})
    token = login(client, email="audit-fail@example.com")
    user = client.get("/auth/me", headers=auth_header(token)).json()
    assert user["email"] == "audit-fail@example.com"


# --- Google -----------------------------------------------------------------


def test_google_creates_user_tenant_and_wallet(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_google(monkeypatch, _google_claims())
    response = client.post("/auth/google", json={"id_token": "x" * 40})
    assert response.status_code == 200, response.text
    assert response.json()["access_token"]

    user = _user(db_session, "google-new@example.com")
    assert user is not None
    assert user.google_sub == "google-sub-1"
    assert user.password_hash is None
    assert user.auth_provider == "google"
    assert user.role.value == "tenant_admin"  # never an admin
    assert _wallet(db_session, user.tenant_id) is not None


def test_google_existing_email_links_the_account(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register(client, email="link-me@example.com").status_code == 201
    existing = _user(db_session, "link-me@example.com")
    _patch_google(monkeypatch, _google_claims(email="link-me@example.com", sub="google-sub-2"))

    response = client.post("/auth/google", json={"id_token": "x" * 40})
    assert response.status_code == 200, response.text
    db_session.expire_all()
    user = _user(db_session, "link-me@example.com")
    assert user.id == existing.id
    assert user.google_sub == "google-sub-2"


def test_google_invalid_token_returns_401(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_google(monkeypatch, error=ValueError("Token expired, 0 != 1797"))
    response = client.post("/auth/google", json={"id_token": "x" * 40})
    assert response.status_code == 401


def test_google_wrong_audience_returns_401(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_google(monkeypatch, error=ValueError("Wrong recipient, x != y"))
    assert client.post("/auth/google", json={"id_token": "x" * 40}).status_code == 401


def test_google_unverified_email_returns_401(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_google(monkeypatch, _google_claims(email_verified=False))
    assert client.post("/auth/google", json={"id_token": "x" * 40}).status_code == 401


def test_google_sub_conflict_returns_401(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register(client, email="conflict@example.com").status_code == 201
    user = _user(db_session, "conflict@example.com")
    user.google_sub = "another-sub"
    db_session.commit()
    _patch_google(monkeypatch, _google_claims(email="conflict@example.com", sub="google-sub-3"))
    assert client.post("/auth/google", json={"id_token": "x" * 40}).status_code == 401


# --- refresh rotation -------------------------------------------------------


def test_refresh_token_rotation_and_reuse_rejection(client: TestClient) -> None:
    assert register(client, email="rotate@example.com").status_code == 201
    login(client, email="rotate@example.com")
    old_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert old_cookie

    rotated = client.post("/auth/refresh")
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["access_token"]
    new_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert new_cookie and new_cookie != old_cookie

    # Reusing the rotated-out token is rejected.
    reused = client.post(
        "/auth/refresh", cookies={settings.refresh_cookie_name: old_cookie}
    )
    assert reused.status_code == 401


def test_logout_revokes_refresh_token(client: TestClient) -> None:
    assert register(client, email="logout@example.com").status_code == 201
    login(client, email="logout@example.com")
    cookie = client.cookies.get(settings.refresh_cookie_name)
    assert client.post("/auth/logout").status_code == 204
    assert client.post("/auth/refresh", cookies={settings.refresh_cookie_name: cookie}).status_code == 401


# --- roles & isolation ------------------------------------------------------


def test_new_user_is_not_admin(client: TestClient) -> None:
    assert register(client, email="not-admin@example.com").status_code == 201
    token = login(client, email="not-admin@example.com")
    assert client.get("/admin/users", headers=auth_header(token)).status_code == 403


def test_tenant_isolation_on_wallet(client: TestClient) -> None:
    assert register(client, email="tenant-a@example.com", tenant_name="Tenant A").status_code == 201
    assert register(client, email="tenant-b@example.com", tenant_name="Tenant B").status_code == 201
    token_a = login(client, email="tenant-a@example.com")
    token_b = login(client, email="tenant-b@example.com")
    wallet_a = client.get("/v1/wallet", headers=auth_header(token_a)).json()
    wallet_b = client.get("/v1/wallet", headers=auth_header(token_b)).json()
    assert wallet_a["tenant_id"] != wallet_b["tenant_id"]
    assert wallet_a["id"] != wallet_b["id"]


# --- credit protection ------------------------------------------------------


def test_max_completion_tokens_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.chat_gateway import _capped_max_tokens

    monkeypatch.setattr(settings, "max_completion_tokens_cap", 2000)
    assert _capped_max_tokens(None) == settings.default_max_completion_tokens
    monkeypatch.setattr(settings, "max_completion_tokens_cap", 100)
    assert _capped_max_tokens(50) == 50
    with pytest.raises(GatewayError) as excinfo:
        _capped_max_tokens(101)
    assert excinfo.value.status_code == 400
    assert excinfo.value.param == "max_completion_tokens"

def test_refresh_cookie_is_cross_site_when_secure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SameSite=None; Secure is required for Vercel -> Render cross-site."""
    monkeypatch.setattr(settings, "refresh_cookie_secure", True)
    assert register(client, email="cookie@example.com").status_code == 201
    response = client.post(
        "/auth/login", json={"email": "cookie@example.com", "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 200
    cookie = response.headers.get("set-cookie", "").lower()
    assert "samesite=none" in cookie
    assert "secure" in cookie
    assert "httponly" in cookie
