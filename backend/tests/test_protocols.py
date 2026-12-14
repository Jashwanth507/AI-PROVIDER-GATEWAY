"""Protocol compatibility tests: Responses API, Anthropic Messages, SDKs.

Provider transports are mocked (Top Billing MockTransport); the gateway
pipeline (auth, routing, reservation, settlement) is fully real.
"""

import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.main import app
from app.models import Transaction, TransactionType, User
from app.services import wallet as wallet_service
from app.services.pricing import configure_model_price
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_model, create_provider

MODEL = "tb-qwen-3-8-flash"
UPSTREAM_KEY = "tb_test_upstream_key_not_a_real_secret"


@pytest.fixture(autouse=True)
def _finalizer_uses_test_db(db_engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stream finalizer opens its own session: keep it off production."""
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    monkeypatch.setattr(
        "app.services.chat_gateway.get_session_factory", lambda: factory
    )


def _chunk(*, content=None, finish=None, usage=None, model="tb-served-model-x"):
    payload = {
        "id": "chatcmpl-stream",
        "object": "chat.completion.chunk",
        "created": 1700000000,
        "model": model,
        "choices": [],
    }
    if content is not None or finish is not None:
        payload["choices"] = [
            {
                "index": 0,
                "delta": {"content": content} if content else {},
                "finish_reason": finish,
            }
        ]
    if usage is not None:
        payload["usage"] = usage
    return f"data: {json.dumps(payload)}\n\n"


STREAM_BODY = "".join(
    [
        _chunk(content="Hello "),
        _chunk(content="world"),
        _chunk(finish="stop"),
        _chunk(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}),
        "data: [DONE]\n\n",
    ]
)


class UpstreamStub:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content.decode() or "{}") if request.content else {}
        if body.get("stream"):
            return httpx.Response(
                200,
                content=STREAM_BODY.encode(),
                headers={"content-type": "text/event-stream", "x-request-id": "tb_req_stream"},
            )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1700000000,
                "model": MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hello world"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
            headers={"x-request-id": "tb_req_proto"},
        )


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


@pytest.fixture(autouse=True)
def _seed_catalogue(db_session: Session) -> None:
    provider = create_provider(
        db_session, name="Top Billing Proto", provider_type="top_billing"
    )
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )


def _credentials(client: TestClient, db_session: Session) -> tuple[str, str]:
    assert register(client, email="owner@example.com", tenant_name="Owner").status_code == 201
    token = login(client, email="owner@example.com")
    tenant_id = db_session.scalar(
        select(User.tenant_id).where(User.email == "owner@example.com")
    )
    wallet_service.credit(
        db_session,
        tenant_id=tenant_id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant_id}",
    )
    key_response = client.post(
        "/api-keys",
        json={"name": "proto", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    assert key_response.status_code == 201, key_response.text
    return key_response.json()["api_key"], token


def test_responses_non_streaming(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    response = client.post(
        "/v1/responses",
        json={"model": MODEL, "input": "Say hi"},
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["object"] == "response"
    assert body["status"] == "completed"
    assert body["output"][0]["content"][0]["text"] == "Hello world"
    assert body["usage"]["total_tokens"] == 12
    settlements = db_session.scalar(
        select(func.count()).select_from(Transaction).where(
            Transaction.transaction_type == TransactionType.SETTLEMENT
        )
    )
    assert settlements == 1


def test_responses_streaming_events(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    with client.stream(
        "POST",
        "/v1/responses",
        json={"model": MODEL, "input": "Say hi", "stream": True},
        headers={"Authorization": f"Bearer {raw_key}"},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "response.created" in body
    assert "response.output_text.delta" in body
    assert "response.completed" in body
    assert "Hello" in body and "world" in body


def test_responses_tools_rejected_before_provider(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    response = client.post(
        "/v1/responses",
        json={"model": MODEL, "input": "hi", "tools": [{"type": "function", "name": "f"}]},
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "capability_not_supported"
    assert upstream.requests == []


def test_messages_non_streaming_with_x_api_key(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    response = client.post(
        "/v1/messages",
        json={
            "model": MODEL,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": "Say hi"}],
        },
        headers={"x-api-key": raw_key, "anthropic-version": "2023-06-01"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["type"] == "message"
    assert body["content"][0]["text"] == "Hello world"
    assert body["stop_reason"] == "end_turn"
    assert body["usage"] == {"input_tokens": 10, "output_tokens": 2}


def test_messages_streaming_events(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    with client.stream(
        "POST",
        "/v1/messages",
        json={
            "model": MODEL,
            "max_tokens": 64,
            "stream": True,
            "messages": [{"role": "user", "content": "Say hi"}],
        },
        headers={"Authorization": f"Bearer {raw_key}"},
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "message_start" in body
    assert "content_block_delta" in body
    assert "message_stop" in body


def test_messages_unknown_model_anthropic_error_shape(client: TestClient, upstream: UpstreamStub, db_session: Session) -> None:
    raw_key, _ = _credentials(client, db_session)
    response = client.post(
        "/v1/messages",
        json={
            "model": "no-such-model",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "hi"}],
        },
        headers={"x-api-key": raw_key},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "error"
    assert body["error"]["type"] == "invalid_request_error"
    assert body["request_id"]
    assert upstream.requests == []


@pytest.mark.anyio
async def test_openai_sdk_chat_and_responses(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    openai = pytest.importorskip("openai")
    raw_key, _ = _credentials(client, db_session)
    transport = httpx.ASGITransport(app=app)
    async with openai.AsyncOpenAI(
        api_key=raw_key,
        base_url="http://testserver/v1",
        http_client=httpx.AsyncClient(transport=transport, base_url="http://testserver"),
    ) as sdk:
        chat = await sdk.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": "Say hi"}],
            max_completion_tokens=16,
        )
        assert chat.choices[0].message.content == "Hello world"
        resp = await sdk.responses.create(model=MODEL, input="Say hi")
        assert resp.output_text == "Hello world"


@pytest.mark.anyio
async def test_anthropic_sdk_messages(
    client: TestClient, upstream: UpstreamStub, db_session: Session
) -> None:
    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")
    raw_key, _ = _credentials(client, db_session)
    transport = httpx2.ASGITransport(app=app)
    async with anthropic.AsyncAnthropic(
        api_key=raw_key,
        base_url="http://testserver",
        http_client=httpx2.AsyncClient(transport=transport, base_url="http://testserver"),
    ) as sdk:
        message = await sdk.messages.create(
            model=MODEL,
            max_tokens=64,
            messages=[{"role": "user", "content": "Say hi"}],
        )
        assert message.content[0].text == "Hello world"
        assert message.stop_reason == "end_turn"
