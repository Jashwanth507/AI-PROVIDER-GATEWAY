"""Pre-hosting tests: request inspection, model discovery filters,
API-key IP allowlist/expiry/caps, outgoing webhook delivery."""

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiRequest, Tenant, Transaction, TransactionType, UsageRecord
from app.services import wallet as wallet_service
from app.services import webhooks as webhooks_service
from tests.auth_helpers import auth_header, login, register
from tests.factories import (
    create_api_key,
    create_model,
    create_provider,
    create_tenant,
    create_user,
)


def _login(client: TestClient, *, email: str, tenant_name: str) -> str:
    assert register(client, email=email, tenant_name=tenant_name).status_code == 201
    return login(client, email=email)


def _developer_key(client: TestClient, *, email: str = "dev@example.com") -> tuple[str, str]:
    token = _login(client, email=email, tenant_name="Dev Tenant")
    response = client.post(
        "/api-keys",
        json={"name": "k", "scopes": ["models:read", "gateway:invoke"]},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["api_key"], token


# ---------------------------------------------------------------------------
# Request inspection
# ---------------------------------------------------------------------------


def test_request_inspection_links_usage_and_ledger(
    client: TestClient, db_session: Session
) -> None:
    raw_key, _ = _developer_key(client)
    session = client.db_session  # type: ignore[attr-defined]
    tenant = session.scalar(select(Tenant).where(Tenant.slug == "dev-tenant"))
    from app.models import ApiKey as _ApiKey

    key_row = session.scalar(
        select(_ApiKey).where(_ApiKey.tenant_id == tenant.id)
    )
    db_session.add(
        ApiRequest(
            tenant_id=tenant.id, api_key_id=key_row.id, user_id=key_row.user_id,
            request_id="gw_inspect_1", requested_model="m1", served_model="m1",
            model_name="m1", provider_name="top_billing", status_code=200,
            latency_ms=42, billing_status="settled",
            developer_charge=Decimal("1.5"), currency="INR", pricing_version=3,
        )
    )
    db_session.add(
        UsageRecord(
            tenant_id=tenant.id, api_key_id=key_row.id,
            provider_name="top_billing", model_name="m1",
            request_id="gw_inspect_1", input_tokens=10, output_tokens=5,
            total_tokens=15, total_cost=Decimal("1.5"),
            provider_total_cost=Decimal("0.5"), currency="INR", pricing_version=3,
        )
    )
    db_session.commit()
    wallet_service.credit(
        db_session, tenant_id=tenant.id, amount=Decimal("10"),
        reason="inspect seed", operation_id="inspect-seed",
    )
    wallet_service.reserve(
        db_session, tenant_id=tenant.id, amount=Decimal("2"),
        gateway_request_id="gw_inspect_1",
    )

    response = client.get(
        "/v1/requests/gw_inspect_1",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["request"]["billing_status"] == "settled"
    assert body["request"]["developer_charge"] == "1.5"
    assert body["usage"]["total_tokens"] == 15
    assert body["usage"]["usage_source"] == "provider"
    assert body["usage"]["provider_total_cost"] == "0.5"
    types = [entry["transaction_type"] for entry in body["ledger"]]
    assert types == ["reservation"]


def test_request_inspection_is_tenant_scoped(
    client: TestClient, db_session: Session
) -> None:
    raw_key_a, _ = _developer_key(client, email="a@example.com")
    raw_key_b, _ = _developer_key(client, email="b@example.com")

    session = client.db_session  # type: ignore[attr-defined]
    from app.models import ApiKey as _ApiKey

    tenant_a = session.scalar(select(Tenant).where(Tenant.slug == "dev-tenant"))
    key_a = session.scalar(select(_ApiKey).where(_ApiKey.tenant_id == tenant_a.id))
    db_session.add(
        ApiRequest(
            tenant_id=tenant_a.id, api_key_id=key_a.id, user_id=key_a.user_id,
            request_id="gw_private_1", requested_model="m", status_code=200,
            latency_ms=1, billing_status="settled",
        )
    )
    db_session.commit()

    own = client.get(
        "/v1/requests/gw_private_1", headers={"Authorization": f"Bearer {raw_key_a}"}
    )
    assert own.status_code == 200
    other = client.get(
        "/v1/requests/gw_private_1", headers={"Authorization": f"Bearer {raw_key_b}"}
    )
    assert other.status_code == 404


# ---------------------------------------------------------------------------
# Model discovery filters + description
# ---------------------------------------------------------------------------


def test_model_discovery_filters_and_description(
    client: TestClient, db_session: Session
) -> None:
    raw_key, _ = _developer_key(client)
    provider = create_provider(db_session, name="Filter TB", provider_type="top_billing")
    vision_model = create_model(db_session, provider, model_name="vision-model")
    vision_model.capabilities = ["chat", "vision"]
    vision_model.supports_streaming = True
    vision_model.provider_metadata = {"description": "Sees images"}
    plain_model = create_model(db_session, provider, model_name="plain-model")
    plain_model.capabilities = ["chat"]
    plain_model.supports_streaming = False
    db_session.commit()

    all_models = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {raw_key}"}
    ).json()["data"]
    by_name = {m["model_name"]: m for m in all_models}
    assert by_name["vision-model"]["description"] == "Sees images"
    assert by_name["plain-model"]["description"] is None

    vision_only = client.get(
        "/v1/models?capability=vision", headers={"Authorization": f"Bearer {raw_key}"}
    ).json()["data"]
    assert [m["model_name"] for m in vision_only] == ["vision-model"]

    streaming_only = client.get(
        "/v1/models?streaming=true", headers={"Authorization": f"Bearer {raw_key}"}
    ).json()["data"]
    assert [m["model_name"] for m in streaming_only] == ["vision-model"]


# ---------------------------------------------------------------------------
# API key IP allowlist / expiry / caps
# ---------------------------------------------------------------------------


def test_api_key_ip_allowlist_enforced(client: TestClient, db_session: Session) -> None:
    token = _login(client, email="ip@example.com", tenant_name="IP Tenant")
    created = client.post(
        "/api-keys",
        json={
            "name": "restricted",
            "scopes": ["models:read"],
            "allowed_ips": ["203.0.113.0/24"],
            "daily_spend_cap": "5.0",
        },
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    raw_key = created.json()["api_key"]
    assert created.json()["daily_spend_cap"] == "5"
    assert created.json()["allowed_ips"] == ["203.0.113.0/24"]

    # TestClient source is "testclient", not in the allowlist.
    response = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {raw_key}"}
    )
    assert response.status_code == 403
    assert "ip_not_allowed" in response.text


def test_api_key_expiry_enforced(client: TestClient, db_session: Session) -> None:
    token = _login(client, email="exp@example.com", tenant_name="Exp Tenant")
    created = client.post(
        "/api-keys",
        json={
            "name": "short-lived",
            "scopes": ["models:read"],
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
        },
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    raw_key = created.json()["api_key"]
    session = client.db_session  # type: ignore[attr-defined]
    from app.models import ApiKey as _ApiKey

    row = session.scalar(
        select(_ApiKey).where(_ApiKey.key_prefix == created.json()["key_prefix"])
    )
    row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    session.commit()

    response = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {raw_key}"}
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Outgoing webhooks
# ---------------------------------------------------------------------------


def test_spend_cap_counts_unclaimed_inflight_holds(db_session: Session) -> None:
    """Non-streaming holds have no API request row yet; they must still
    count against the key cap so concurrent requests cannot overshoot."""
    from app.services import wallet as wallet_service
    from app.services.wallet import SpendCapExceeded

    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    key = create_api_key(db_session, tenant)
    db_session.commit()
    wallet_service.ensure_wallet(db_session, tenant.id)
    wallet_service.credit(
        db_session, tenant_id=tenant.id, amount=Decimal("1000"),
        reason="cap test seed", operation_id="cap-seed-1",
    )

    wallet_service.reserve(
        db_session, tenant_id=tenant.id, amount=Decimal("60"),
        gateway_request_id="gw-cap-1", api_key_id=key.id,
        daily_spend_cap=Decimal("100"),
    )
    try:
        with pytest.raises(SpendCapExceeded):
            wallet_service.reserve(
                db_session, tenant_id=tenant.id, amount=Decimal("60"),
                gateway_request_id="gw-cap-2", api_key_id=key.id,
                daily_spend_cap=Decimal("100"),
            )
    finally:
        db_session.rollback()


def test_webhook_crud_delivery_signature_and_dedup(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _login(client, email="wh@example.com", tenant_name="WH Tenant")
    created = client.post(
        "/v1/webhooks",
        json={
            "url": "https://receiver.example.invalid/hook",
            "events": ["wallet.credited"],
        },
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    secret = created.json()["secret"]
    assert secret.startswith("whsec_")

    listed = client.get("/v1/webhooks", headers=auth_header(token))
    assert listed.status_code == 200
    assert "secret" not in listed.text

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(
        webhooks_service, "transport", httpx.MockTransport(handler)
    )
    tenant = db_session.scalar(select(Tenant).where(Tenant.slug == "wh-tenant"))
    attempts = webhooks_service.deliver_event(
        db_session,
        tenant_id=tenant.id,
        event_type="wallet.credited",
        data={"payment_id": "pay_1", "amount_minor": 10000, "currency": "INR"},
        dedup_key="payment:order-1",
    )
    assert attempts == 1
    assert len(captured) == 1
    request = captured[0]
    event_id = request.headers["x-webhook-id"]
    timestamp = request.headers["x-webhook-timestamp"]
    expected = "sha256=" + hmac.new(
        secret.encode(),
        f"{event_id}.{timestamp}.".encode() + request.content,
        hashlib.sha256,
    ).hexdigest()
    assert request.headers["x-webhook-signature"] == expected

    # Dedup: same dedup key must not deliver again.
    again = webhooks_service.deliver_event(
        db_session,
        tenant_id=tenant.id,
        event_type="wallet.credited",
        data={"payment_id": "pay_1"},
        dedup_key="payment:order-1",
    )
    assert again == 0
    assert len(captured) == 1
