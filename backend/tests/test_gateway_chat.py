"""Unified gateway endpoint tests with mocked Top Billing responses."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.main import app
from app.models import (
    ApiKey,
    ApiRequest,
    Model,
    Tenant,
    TenantStatus,
    Transaction,
    TransactionType,
    UsageRecord,
    User,
    UserStatus,
    Wallet,
)
from app.services import wallet as wallet_service
from app.services.pricing import configure_model_price
from app.services.wallet import WalletError
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_model, create_provider

UPSTREAM_KEY = "tb_test_upstream_key_not_a_real_secret"
MODEL = "tb-qwen-3-8-flash"


@pytest.fixture(autouse=True)
def _seed_catalogue(db_session: Session) -> None:
    """The routing engine resolves models from the catalogue."""
    provider = create_provider(
        db_session, name="Top Billing Test", provider_type="top_billing"
    )
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )


def _completion_response(
    *,
    model: str = MODEL,
    content: str = "OK",
    usage: tuple[int, int, int] = (12, 5, 17),
    request_id: str = "tb_req_test123",
    created: int = 1_700_000_000,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": usage[0],
                "completion_tokens": usage[1],
                "total_tokens": usage[2],
            },
        },
        headers={
            "x-request-id": request_id,
            "x-ratelimit-remaining-requests": "9",
        },
    )


def _error_response(
    status_code: int, request_id: str = "tb_req_error"
) -> httpx.Response:
    headers = {"x-request-id": request_id}
    if status_code == 429:
        headers["retry-after"] = "7"
    return httpx.Response(
        status_code, json={"error": {"message": "upstream detail"}}, headers=headers
    )


class UpstreamStub:
    """MockTransport handler that records requests and returns a configurable response."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = lambda request: _completion_response()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


@pytest.fixture()
def upstream() -> UpstreamStub:
    stub = UpstreamStub()
    tb_client = TopBillingClient(
        api_key=UPSTREAM_KEY,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(stub),
    )
    app.dependency_overrides[get_top_billing_client] = lambda: tb_client
    try:
        yield stub
    finally:
        app.dependency_overrides.pop(get_top_billing_client, None)


def _developer_credentials(
    client: TestClient,
    *,
    scopes: tuple[str, ...] = ("gateway:invoke",),
    email: str = "owner@example.com",
    tenant_name: str = "Acme Corp",
) -> tuple[dict, str]:
    assert register(client, email=email, tenant_name=tenant_name).status_code == 201
    token = login(client, email=email)

    session = client.db_session  # type: ignore[attr-defined]
    tenant_id = session.scalar(
        select(User.tenant_id).where(User.email == email.lower())
    )
    wallet_service.credit(
        session,
        tenant_id=tenant_id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant_id}",
    )

    response = client.post(
        "/api-keys",
        json={"name": "gateway test key", "scopes": list(scopes)},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json(), token


def _payload(**overrides) -> dict:
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": "Say OK."}],
        "max_completion_tokens": 16,
    }
    payload.update(overrides)
    return payload


def _post_chat(
    client: TestClient,
    api_key: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
):
    request_headers = {"Authorization": f"Bearer {api_key}"}
    if headers:
        request_headers.update(headers)
    return client.post(
        "/v1/chat/completions",
        json=payload if payload is not None else _payload(),
        headers=request_headers,
    )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_valid_developer_api_key(client: TestClient, upstream: UpstreamStub) -> None:
    key_data, _ = _developer_credentials(client)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200, response.text
    assert len(upstream.requests) == 1


def test_invalid_api_key(client: TestClient, upstream: UpstreamStub) -> None:
    response = _post_chat(client, "aig_live_000000000000_wrongsecret")

    assert response.status_code == 401
    assert upstream.requests == []


def test_missing_api_key(client: TestClient, upstream: UpstreamStub) -> None:
    response = client.post("/v1/chat/completions", json=_payload())

    assert response.status_code == 401
    assert upstream.requests == []


def test_expired_api_key(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)
    api_key = db_session.get(ApiKey, uuid.UUID(key_data["id"]))
    api_key.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 401
    assert upstream.requests == []


def test_revoked_api_key(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, token = _developer_credentials(client)
    revoke = client.delete(
        f"/api-keys/{key_data['id']}", headers=auth_header(token)
    )
    assert revoke.status_code == 200

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 401
    assert upstream.requests == []


def test_missing_gateway_invoke_scope(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client, scopes=("models:read",))

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 403
    assert "gateway:invoke" in response.json()["error"]["message"]
    assert upstream.requests == []


def test_inactive_user(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)
    user = db_session.scalar(select(User))
    user.status = UserStatus.DISABLED
    db_session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 401
    assert upstream.requests == []


def test_inactive_tenant(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)
    tenant = db_session.scalar(select(Tenant))
    tenant.status = TenantStatus.SUSPENDED
    db_session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 401
    assert upstream.requests == []


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------

INVALID_PAYLOADS = [
    {"messages": [{"role": "user", "content": "hi"}]},  # missing model
    _payload(model=""),
    _payload(messages=[]),
    _payload(messages=[{"role": "robot", "content": "hi"}]),
    _payload(messages=[{"role": "user", "content": ""}]),
    _payload(max_completion_tokens=0),
    _payload(max_completion_tokens=999_999),
    _payload(temperature=3),
    _payload(n=2),  # unsupported parameter
]


@pytest.mark.parametrize("payload", INVALID_PAYLOADS)
def test_invalid_request_is_rejected(
    client: TestClient, upstream: UpstreamStub, payload: dict
) -> None:
    key_data, _ = _developer_credentials(client)

    response = _post_chat(client, key_data["api_key"], payload)

    assert response.status_code == 422
    assert upstream.requests == []


def test_oversized_request_is_rejected(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    huge_content = "x" * 1_100_000

    response = _post_chat(
        client,
        key_data["api_key"],
        _payload(messages=[{"role": "user", "content": huge_content}]),
    )

    assert response.status_code == 413
    assert upstream.requests == []


# ---------------------------------------------------------------------------
# Provider behavior
# ---------------------------------------------------------------------------


def test_unsupported_model_returns_400(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: _error_response(404)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "model_not_found"
    assert response.json()["error"]["param"] == "model"


@pytest.mark.parametrize(
    ("upstream_status", "expected_status", "expected_code"),
    [
        (401, 502, "upstream_authentication_error"),
        (403, 502, "upstream_permission_error"),
        (402, 502, "upstream_insufficient_credit"),
        (429, 503, "upstream_rate_limit"),
        (500, 502, "upstream_server_error"),
    ],
)
def test_upstream_error_mapping(
    client: TestClient,
    upstream: UpstreamStub,
    upstream_status: int,
    expected_status: int,
    expected_code: str,
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: _error_response(upstream_status)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == expected_code
    assert response.headers["x-upstream-request-id"] == "tb_req_error"
    if upstream_status == 429:
        assert response.headers["retry-after"] == "7"


def test_upstream_connection_error(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    upstream.handler = handler

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_connection_error"


def test_upstream_timeout(client: TestClient, upstream: UpstreamStub) -> None:
    key_data, _ = _developer_credentials(client)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    upstream.handler = handler

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "upstream_timeout"


def test_upstream_malformed_response(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: httpx.Response(200, content=b"not-json")

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_invalid_response"


# ---------------------------------------------------------------------------
# Response normalization
# ---------------------------------------------------------------------------


def test_response_is_openai_compatible_and_preserves_upstream_values(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: _completion_response(
        model="tb-served-model-x", content="Hello", usage=(12, 5, 17)
    )

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200
    assert response.json() == {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1_700_000_000,
        "model": "tb-served-model-x",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Hello"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 5,
            "total_tokens": 17,
        },
    }
    assert response.headers["x-gateway-request-id"].startswith("gw_")
    assert response.headers["x-upstream-request-id"] == "tb_req_test123"
    assert response.headers["x-usage-recorded"] == "true"


def test_routing_metadata_is_recorded(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: _completion_response(
        model="tb-served-model-x"
    )

    assert _post_chat(client, key_data["api_key"]).status_code == 200

    row = db_session.scalar(select(ApiRequest))
    assert row.requested_model == MODEL
    assert row.served_model == "tb-served-model-x"
    assert row.routing_metadata is not None
    assert row.routing_metadata["strategy"] == "priority"
    assert row.routing_metadata["attempts"][0]["success"] is True


def test_secrets_are_not_exposed(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)

    response = _post_chat(client, key_data["api_key"])

    assert UPSTREAM_KEY not in response.text
    assert key_data["api_key"] not in response.text
    for value in response.headers.values():
        assert UPSTREAM_KEY not in value
        assert key_data["api_key"] not in value


def test_request_forwarding_and_idempotency(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)

    _post_chat(
        client,
        key_data["api_key"],
        _payload(temperature=0.7),
        headers={"Idempotency-Key": "client-idem-1"},
    )
    forwarded = upstream.requests[-1]
    assert forwarded.headers["idempotency-key"] == "client-idem-1"
    assert forwarded.headers["authorization"] == f"Bearer {UPSTREAM_KEY}"
    sent = json.loads(forwarded.content)
    assert sent["model"] == MODEL
    assert sent["messages"] == [{"role": "user", "content": "Say OK."}]
    assert sent["max_completion_tokens"] == 16
    assert sent["temperature"] == 0.7
    assert sent["stream"] is False
    assert "tenant_id" not in sent

    _post_chat(client, key_data["api_key"])
    assert upstream.requests[-1].headers["idempotency-key"].startswith("gw-")


# ---------------------------------------------------------------------------
# Tenant isolation and recording
# ---------------------------------------------------------------------------


def test_records_belong_to_authenticated_tenant(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    first, _ = _developer_credentials(
        client, email="a@example.com", tenant_name="Tenant A"
    )
    _developer_credentials(client, email="b@example.com", tenant_name="Tenant B")

    assert _post_chat(client, first["api_key"]).status_code == 200

    tenant_a = db_session.scalar(select(Tenant).where(Tenant.slug == "tenant-a"))
    request_row = db_session.scalar(select(ApiRequest))
    usage_row = db_session.scalar(select(UsageRecord))
    assert request_row.tenant_id == tenant_a.id
    assert usage_row.tenant_id == tenant_a.id
    assert usage_row.total_tokens == 17


def test_client_supplied_tenant_id_is_not_used(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    first, _ = _developer_credentials(
        client, email="a@example.com", tenant_name="Tenant A"
    )
    _developer_credentials(client, email="b@example.com", tenant_name="Tenant B")
    tenant_b = db_session.scalar(select(Tenant).where(Tenant.slug == "tenant-b"))

    # Header is ignored; body field is rejected as unsupported.
    response = _post_chat(
        client, first["api_key"], headers={"X-Tenant-Id": str(tenant_b.id)}
    )
    assert response.status_code == 200
    request_row = db_session.scalar(select(ApiRequest))
    assert request_row.tenant_id != tenant_b.id

    rejected = _post_chat(
        client, first["api_key"], _payload(tenant_id=str(tenant_b.id))
    )
    assert rejected.status_code == 422


def test_failed_request_is_recorded_without_usage(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)
    upstream.handler = lambda request: _error_response(500)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 502
    request_row = db_session.scalar(select(ApiRequest))
    assert request_row.status_code == 502
    assert request_row.requested_model == MODEL
    assert request_row.served_model is None
    assert request_row.error_type == "ProviderUnavailableError"
    assert db_session.scalar(select(func.count()).select_from(UsageRecord)) == 0


def test_gateway_bills_once_per_successful_request(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    key_data, _ = _developer_credentials(client)

    assert _post_chat(client, key_data["api_key"]).status_code == 200

    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance == Decimal("0")
    assert wallet.balance < Decimal("100")

    types = [
        transaction.transaction_type.value
        for transaction in db_session.scalars(select(Transaction)).all()
    ]
    assert types.count("reservation") == 1
    assert types.count("settlement") == 1


def test_persistence_failure_still_returns_upstream_response(
    client: TestClient, upstream: UpstreamStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_data, _ = _developer_credentials(client)

    def _explode(*args, **kwargs):
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(
        "app.services.chat_gateway._record_successful_request", _explode
    )

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200
    assert response.headers["x-usage-recorded"] == "false"


def test_settlement_failure_keeps_reservation_for_reconciliation(
    client: TestClient,
    upstream: UpstreamStub,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key_data, _ = _developer_credentials(client)

    def _fail(*args, **kwargs):
        raise WalletError("simulated settlement failure")

    monkeypatch.setattr("app.services.chat_gateway.wallet_service.settle", _fail)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200
    assert response.headers["x-usage-recorded"] == "false"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance > 0
    row = db_session.scalar(select(ApiRequest))
    assert row.billing_status == "reconciliation_required"


def test_usage_insert_failure_rolls_back_settlement(
    client: TestClient,
    upstream: UpstreamStub,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key_data, _ = _developer_credentials(client)

    class _BrokenUsage:
        def __init__(self, **kwargs):
            raise SQLAlchemyError("simulated usage insert failure")

    monkeypatch.setattr("app.services.chat_gateway.UsageRecord", _BrokenUsage)

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200
    assert response.headers["x-usage-recorded"] == "false"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    # Settlement was rolled back with the failed usage insert.
    assert wallet.balance == Decimal("100")
    assert wallet.reserved_balance > 0
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.transaction_type == TransactionType.SETTLEMENT)
        )
        == 0
    )


# ---------------------------------------------------------------------------
# Streaming limitation
# ---------------------------------------------------------------------------


def test_streaming_rejects_unknown_model(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)

    response = _post_chat(
        client,
        key_data["api_key"],
        _payload(stream=True, model="not-in-catalogue"),
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "model_not_found"
    assert upstream.requests == []


def test_suspended_wallet_rejected_before_provider(
    client: TestClient, db_session: Session, upstream: UpstreamStub
) -> None:
    from app.models.enums import WalletStatus

    key_data, _ = _developer_credentials(client)
    session = client.db_session  # type: ignore[attr-defined]
    tenant_id = session.scalar(
        select(User.tenant_id).where(User.email == "owner@example.com")
    )
    wallet = session.scalar(select(Wallet).where(Wallet.tenant_id == tenant_id))
    wallet.status = WalletStatus.SUSPENDED
    session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "wallet_inactive"
    assert upstream.requests == []


def test_pricing_currency_mismatch_rejected_before_provider(
    client: TestClient, db_session: Session, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    model = db_session.scalar(select(Model).where(Model.model_name == MODEL))
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
        currency="USD",
    )

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "pricing_currency_mismatch"
    assert upstream.requests == []


def test_vision_capability_rejected_before_reservation(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    payload = _payload(
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "What is this?"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "https://example.invalid/x.png"},
                    },
                ],
            }
        ]
    )

    response = _post_chat(client, key_data["api_key"], payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "capability_not_supported"
    assert response.json()["error"]["param"] == "model"
    assert response.json()["request_id"]
    assert response.headers["x-request-id"] == response.headers["x-gateway-request-id"]
    assert upstream.requests == []


def test_tools_capability_rejected_before_reservation(
    client: TestClient, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    payload = _payload(
        tools=[{"type": "function", "function": {"name": "lookup"}}]
    )

    response = _post_chat(client, key_data["api_key"], payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "capability_not_supported"
    assert response.json()["error"]["param"] == "tools"
    assert upstream.requests == []


def test_spend_cap_rejected_before_provider(
    client: TestClient, db_session: Session, upstream: UpstreamStub
) -> None:
    key_data, _ = _developer_credentials(client)
    session = client.db_session  # type: ignore[attr-defined]
    key_row = session.scalar(
        select(ApiKey).where(ApiKey.key_prefix == key_data["key_prefix"])
    )
    key_row.daily_spend_cap = Decimal("0.000010")  # below any reservation
    session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 402
    assert response.json()["error"]["code"] == "spend_limit_reached"
    assert upstream.requests == []


def test_spend_warning_header_near_cap(
    client: TestClient,
    db_session: Session,
    upstream: UpstreamStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal as _Decimal

    key_data, _ = _developer_credentials(client)
    session = client.db_session  # type: ignore[attr-defined]
    key_row = session.scalar(
        select(ApiKey).where(ApiKey.key_prefix == key_data["key_prefix"])
    )
    # Pin the reservation so this test isolates the warning-header logic from
    # the (separately tested) reservation buffer formula: cap 0.000650 passes
    # 0.000552 and lands at 84% counting the in-flight hold.
    monkeypatch.setattr(
        "app.services.chat_gateway.calculate_reservation",
        lambda *args, **kwargs: _Decimal("0.000552"),
    )
    key_row.daily_spend_cap = Decimal("0.000650")
    session.commit()

    response = _post_chat(client, key_data["api_key"])

    assert response.status_code == 200, response.text
    assert "key_daily=84%" in response.headers.get("x-spend-warning", "")
