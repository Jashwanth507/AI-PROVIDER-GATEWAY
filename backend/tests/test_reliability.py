"""Step 11 reliability tests: health, metrics, rate limiting, logging
redaction, alerting, operations visibility (isolated SQLite; PG pool test
is opt-in via WALLET_TEST_DATABASE_URL)."""

import json
import os
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings, validate_startup_config
from app.core.logging import redact
from app.core.rate_limit import RateLimiter, limiter
from app.db.session import dispose_engine
from app.models import ApiRequest, User, UserRole
from app.services import alerting as alerting_service
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_api_key, create_tenant, create_user


def _super_admin_token(client: TestClient, db_session: Session) -> str:
    assert register(client, email="admin@example.com", tenant_name="Admin T").status_code == 201
    token = login(client, email="admin@example.com")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.role = UserRole.SUPER_ADMIN
    db_session.commit()
    return token


def _dev_key(client: TestClient) -> str:
    assert register(client, email="dev@example.com", tenant_name="Dev T").status_code == 201
    token = login(client, email="dev@example.com")
    response = client.post(
        "/api-keys",
        json={"name": "k", "scopes": ["models:read", "gateway:invoke"]},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["api_key"]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def test_live_and_ready(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.api.routes.health.check_database_connection", lambda: True,
        raising=False,
    )
    monkeypatch.setattr(settings, "db_host", "db.example.invalid")
    monkeypatch.setattr(settings, "db_user", "svc")
    monkeypatch.setattr(settings, "db_password", "not-a-real-password")

    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = client.get("/health/ready")
    assert ready.status_code == 200, ready.text
    body = ready.json()
    assert body["status"] == "ready"
    assert body["components"]["database"]["status"] == "ok"
    assert body["components"]["configuration"]["status"] == "ok"
    assert "circuit_breakers" in body["components"]
    assert body["timestamp"]
    assert "postgresql" not in ready.text.lower()
    assert "not-a-real-password" not in ready.text


def test_ready_fails_when_database_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.routes.health.check_database_connection", lambda: False,
        raising=False,
    )
    monkeypatch.setattr(settings, "db_host", "db.example.invalid")
    monkeypatch.setattr(settings, "db_user", "svc")
    monkeypatch.setattr(settings, "db_password", "not-a-real-password")

    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"
    assert ready.json()["components"]["database"]["status"] == "unavailable"
    # Liveness is unaffected by dependency failure.
    assert client.get("/health/live").status_code == 200


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_metrics_requires_auth_and_exposes_safe_series(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "metrics_token", SecretStr(""))
    assert client.get("/metrics").status_code == 401

    token = _super_admin_token(client, db_session)
    response = client.get("/metrics", headers=auth_header(token))
    assert response.status_code == 200, response.text
    assert "gateway_db_up 1" in response.text
    assert "gateway_requests_total" in response.text
    assert "gateway_circuit_open" in response.text
    assert "gateway_reconciliation_required_requests" in response.text

    monkeypatch.setattr(settings, "metrics_token", SecretStr("scraper-secret-value"))
    denied = client.get("/metrics", headers=auth_header(token))
    assert denied.status_code == 401
    allowed = client.get(
        "/metrics", headers={"X-Metrics-Token": "scraper-secret-value"}
    )
    assert allowed.status_code == 200
    assert "scraper-secret-value" not in allowed.text


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------


def test_rate_limit_returns_429_with_retry_after(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_per_key_per_minute", 3)
    limiter.clear()
    api_key = _dev_key(client)

    statuses = [
        client.get(
            "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
        ).status_code
        for _ in range(4)
    ]
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3] == 429

    limited = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1


def test_rate_limiter_concurrent_checks_are_exact() -> None:
    local = RateLimiter()
    barrier = threading.Barrier(20)
    allowed: list[bool] = []

    def worker() -> None:
        barrier.wait(timeout=10)
        ok, _retry, _remaining = local.check("key", "identity-1", 5, now=1000.0)
        allowed.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert allowed.count(True) == 5


# ---------------------------------------------------------------------------
# Logging redaction + startup validation
# ---------------------------------------------------------------------------


def test_log_redaction_strips_secrets() -> None:
    raw = (
        "Authorization: Bearer abc.def.ghi api_key=aig_live_123_secret "
        "password=hunter2 postgresql://user:pw123@db.example/x "
        "token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart"
    )
    cleaned = redact(raw)
    for secret in ("abc.def.ghi", "aig_live_123_secret", "hunter2", "pw123", "eyJhbGciOiJIUzI1NiJ9"):
        assert secret not in cleaned


def test_startup_validation_reports_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "cors_origins", "*")
    monkeypatch.setattr(settings, "jwt_secret", SecretStr("super-secret-value"))
    problems = validate_startup_config(settings)
    messages = [message for _level, message in problems]
    assert any("CORS" in message for message in messages)
    assert all("super-secret-value" not in message for message in messages)


def test_cors_preflight_allows_x_api_key_header() -> None:
    """Anthropic-style x-api-key auth and the client request id must pass
    browser CORS preflight."""
    from app.main import app as fastapi_app

    test_client = TestClient(fastapi_app)  # no lifespan needed for preflight
    response = test_client.options(
        "/v1/messages",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-api-key,content-type,x-request-id",
        },
    )
    assert response.status_code == 200
    allowed = response.headers.get("access-control-allow-headers", "").lower()
    assert "x-api-key" in allowed
    assert "x-request-id" in allowed


# ---------------------------------------------------------------------------
# Alerting
# ---------------------------------------------------------------------------


def test_alert_dispatch_without_destination_is_honest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "alert_webhook_url", "")
    monkeypatch.setattr(settings, "alert_cooldown_seconds", 300)
    alerting_service.dispatcher.clear()

    first = alerting_service.dispatch_test_alert()
    assert first["delivered"] is False
    assert first["destination_configured"] is False
    assert first["suppressed_cooldown"] is False

    second = alerting_service.dispatch_test_alert()
    assert second["suppressed_cooldown"] is True
    alerting_service.dispatcher.clear()


# ---------------------------------------------------------------------------
# Operations visibility + stale sweep
# ---------------------------------------------------------------------------


def _seed_stale(db_session: Session):
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    key = create_api_key(db_session, tenant)
    old = ApiRequest(
        tenant_id=tenant.id, api_key_id=key.id, user_id=user.id,
        request_id="gw_stale_1", requested_model="m", status_code=200,
        latency_ms=10, stream_status="started", billing_status="reserved",
    )
    old.created_at = old.created_at - timedelta(hours=2) if old.created_at else old.created_at
    from datetime import datetime, timezone

    old.created_at = datetime.now(timezone.utc) - timedelta(hours=2)
    recent = ApiRequest(
        tenant_id=tenant.id, api_key_id=key.id, user_id=user.id,
        request_id="gw_fresh_1", requested_model="m", status_code=200,
        latency_ms=10, stream_status="started", billing_status="reserved",
    )
    db_session.add_all([old, recent])
    db_session.commit()
    return tenant


def test_operations_overview_and_stale_sweep(
    client: TestClient, db_session: Session
) -> None:
    _seed_stale(db_session)
    token = _super_admin_token(client, db_session)

    overview = client.get("/admin/operations/overview", headers=auth_header(token))
    assert overview.status_code == 200, overview.text
    body = overview.json()
    stale_ids = [row["request_id"] for row in body["stale_reservations"]]
    assert stale_ids == ["gw_stale_1"]
    assert "circuit_breakers" in body

    marked = client.post(
        "/admin/operations/stale-reservations/mark-reconciliation",
        json={"older_than_minutes": 30, "limit": 10},
        headers=auth_header(token),
    )
    assert marked.status_code == 200, marked.text
    assert marked.json() == {"marked": 1, "request_ids": ["gw_stale_1"]}

    db_session.expire_all()
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == "gw_stale_1")
    )
    assert row.billing_status == "reconciliation_required"
    audit = (row.routing_metadata or {}).get("reconciliation_actions", [])
    assert audit and audit[-1]["action"] == "stale_reservation_sweep"

    again = client.post(
        "/admin/operations/stale-reservations/mark-reconciliation",
        json={"older_than_minutes": 30, "limit": 10},
        headers=auth_header(token),
    )
    assert again.json()["marked"] == 0  # idempotent


def test_operations_endpoints_require_super_admin(
    client: TestClient, db_session: Session
) -> None:
    assert client.get("/admin/operations/overview").status_code == 401
    assert register(client, email="dev@example.com", tenant_name="Dev T").status_code == 201
    dev_token = login(client, email="dev@example.com")
    response = client.get(
        "/admin/operations/overview", headers=auth_header(dev_token)
    )
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Security headers + pool exhaustion (opt-in PG) + shutdown
# ---------------------------------------------------------------------------


def test_security_headers_present(client: TestClient) -> None:
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]


def test_engine_dispose_is_idempotent() -> None:
    dispose_engine()
    dispose_engine()  # second call must be a safe no-op


@pytest.mark.skipif(
    not os.getenv("WALLET_TEST_DATABASE_URL"),
    reason="WALLET_TEST_DATABASE_URL is not set (disposable PostgreSQL required)",
)
def test_pool_exhaustion_times_out_safely() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import TimeoutError as PoolTimeoutError

    url = os.environ["WALLET_TEST_DATABASE_URL"]
    engine = create_engine(url, pool_size=1, max_overflow=0, pool_timeout=1)
    try:
        with engine.connect() as first:
            first.execute(text("SELECT 1"))
            with pytest.raises(PoolTimeoutError):
                with engine.connect() as second:
                    second.execute(text("SELECT 1"))
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Distributed (Redis) rate limiting + store failure policy
# ---------------------------------------------------------------------------


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.data[key] = self.data.get(key, 0) + 1
        return self.data[key]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def ping(self) -> bool:
        return True


@pytest.mark.anyio
async def test_redis_store_shared_across_workers() -> None:
    from app.core.rate_limit import RedisRateLimiter

    shared = FakeRedis()
    worker_a = RedisRateLimiter(shared)
    worker_b = RedisRateLimiter(shared)

    allowed = 0
    for worker in (worker_a, worker_b) * 5:
        ok, _retry, _remaining = await worker.check(
            "key", "same-api-key", 5
        )
        allowed += int(ok)
    assert allowed == 5  # shared store enforces one global limit


def test_rate_limit_store_failure_policy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.core.rate_limit as rate_limit_module

    class FailingRedis:
        async def incr(self, key: str):
            raise RuntimeError("redis down")

        async def expire(self, key: str, seconds: int):
            return True

        async def ping(self):
            raise RuntimeError("redis down")

    api_key = _dev_key(client)

    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "redis_url", "redis://fake")
    monkeypatch.setattr(rate_limit_module, "_redis_client", FailingRedis())
    monkeypatch.setattr(rate_limit_module, "_redis_client_url", "redis://fake")
    monkeypatch.setattr(settings, "rate_limit_store_failure_policy", "open")
    limiter.clear()

    # Open policy: gateway traffic degrades open when the store is down.
    degraded = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {api_key}"}
    )
    assert degraded.status_code == 200
    # Auth endpoints fail closed regardless of the general policy.
    auth_attempt = client.post(
        "/auth/login", json={"email": "dev@example.com", "password": "x"}
    )
    assert auth_attempt.status_code == 429
    assert auth_attempt.headers["retry-after"] == "30"


# ---------------------------------------------------------------------------
# Alert delivery retries
# ---------------------------------------------------------------------------


def test_alert_delivery_retries_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.setattr(settings, "alert_webhook_url", "https://alerts.example.invalid/hook")
    monkeypatch.setattr(settings, "alert_cooldown_seconds", 0)
    monkeypatch.setattr(settings, "alert_delivery_attempts", 2)
    alerting_service.dispatcher.clear()
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json={"ok": True})

    alerting_service.dispatcher.transport = httpx.MockTransport(handler)
    try:
        result = alerting_service.dispatch_test_alert()
        assert result["delivered"] is True
        assert result["attempts"] == 2
        assert result["destination_configured"] is True
    finally:
        alerting_service.dispatcher.transport = None
        alerting_service.dispatcher.clear()


# ---------------------------------------------------------------------------
# Pricing readiness
# ---------------------------------------------------------------------------


def test_pricing_readiness_report(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import Model as _Model  # local alias to avoid clash
    from app.services.pricing import configure_model_price as _configure
    from tests.factories import create_model as _cm
    from tests.factories import create_provider as _cp

    provider = _cp(db_session, name="Readiness TB", provider_type="top_billing")
    priced = _cm(db_session, provider, model_name="ready-model")
    unpriced = _cm(db_session, provider, model_name="unpriced-model")
    db_session.commit()
    _configure(
        db_session,
        model_id=priced.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
        provider_input_cost_per_million=Decimal("5"),
        provider_output_cost_per_million=Decimal("10"),
    )
    monkeypatch.setattr(settings, "tb_api_key", SecretStr("test-tb-key"))
    token = _super_admin_token(client, db_session)

    response = client.get("/admin/pricing/readiness", headers=auth_header(token))
    assert response.status_code == 200, response.text
    body = response.json()
    by_name = {row["model_name"]: row for row in body["models"]}
    assert by_name["ready-model"]["ready"] is True
    assert by_name["ready-model"]["provider_costs_configured"] is True
    assert by_name["unpriced-model"]["ready"] is False
    assert "no_active_developer_price" in by_name["unpriced-model"]["issues"]
    assert body["models_ready"] == 1
    assert _Model is not None  # silence unused import lint in test context


def test_alert_payload_shaping_for_chat_receivers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    captured: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, json={"ok": True})

    alerting_service.dispatcher.transport = httpx.MockTransport(handler)
    monkeypatch.setattr(settings, "alert_cooldown_seconds", 0)
    monkeypatch.setattr(settings, "alert_delivery_attempts", 1)
    try:
        monkeypatch.setattr(
            settings, "alert_webhook_url",
            "https://hooks.slack.com/services/T000/B000/xxxx",
        )
        alerting_service.dispatcher.clear()
        result = alerting_service.dispatch_test_alert()
        assert result["delivered"] is True
        slack_body = json.loads(captured[-1])
        assert "text" in slack_body and "test alert" in slack_body["text"].lower()

        monkeypatch.setattr(
            settings, "alert_webhook_url",
            "https://discord.com/api/webhooks/123/abc",
        )
        alerting_service.dispatcher.clear()
        result = alerting_service.dispatch_test_alert()
        assert result["delivered"] is True
        discord_body = json.loads(captured[-1])
        assert "content" in discord_body
        assert discord_body["embeds"][0]["title"] == "test_alert"
    finally:
        alerting_service.dispatcher.transport = None
        alerting_service.dispatcher.clear()

def test_cors_origin_regex_allows_vercel_previews() -> None:
    """The configured regex pattern admits this project's Vercel previews."""
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.testclient import TestClient

    preview = "https://ai-provider-gateway-lz12rk7pk-231501506-6906s-projects.vercel.app"
    regex_app = FastAPI()
    regex_app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_origin_regex=r"https://ai-provider-gateway-.*\.vercel\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @regex_app.get("/ping")
    def ping() -> dict:
        return {"ok": True}

    client = TestClient(regex_app)
    allowed = client.options(
        "/ping",
        headers={"Origin": preview, "Access-Control-Request-Method": "GET"},
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == preview
    assert allowed.headers["access-control-allow-credentials"] == "true"

    denied = client.options(
        "/ping",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert denied.status_code == 400
