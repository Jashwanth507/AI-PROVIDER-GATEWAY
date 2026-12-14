"""Gateway streaming tests: SSE forwarding, usage recording and lifecycle."""

import asyncio
import json
import threading
import time
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.auth.context import ApiKeyContext
from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.main import app
from app.models import ApiKey, ApiRequest, Transaction, UsageRecord, User, Wallet
from app.providers.base import (
    BaseProvider,
    ProviderKind,
    ProviderStreamEvent,
    StreamEventType,
)
from app.providers.errors import ProviderInvalidRequest
from app.providers.dependencies import get_provider_registry
from app.providers.registry import ProviderRegistry
from app.routing.engine import RouteStream
from app.schemas.chat import ChatCompletionAPIRequest
from app.services import wallet as wallet_service
from app.services.chat_gateway import (
    _format_stream_event,
    handle_chat_completion_stream,
)
from app.services.pricing import configure_model_price
from app.services.wallet import WalletError
from tests.auth_helpers import auth_header, login, register
from tests.factories import create_api_key, create_model, create_provider, create_tenant, create_user

MODEL = "tb-qwen-3-8-flash"
UPSTREAM_KEY = "tb_test_upstream_key_not_a_real_secret"


@pytest.fixture(autouse=True)
def _seed_catalogue(db_session: Session) -> None:
    provider = create_provider(
        db_session, name="Top Billing Stream Test", provider_type="top_billing"
    )
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )


@pytest.fixture(autouse=True)
def _finalizer_uses_test_db(db_engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stream finalizer opens its own session: keep it off Supabase."""
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    monkeypatch.setattr(
        "app.services.chat_gateway.get_session_factory", lambda: factory
    )


def _developer_key(client: TestClient) -> str:
    assert register(client).status_code == 201
    token = login(client)
    session = client.db_session  # type: ignore[attr-defined]
    tenant_id = session.scalar(
        select(User.tenant_id).where(User.email == "owner@example.com")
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
        json={"name": "stream", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["api_key"]


def _payload(**overrides) -> dict:
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": "Hi"}],
        "max_completion_tokens": 16,
        "stream": True,
    }
    payload.update(overrides)
    return payload


def _chunk(
    *,
    content: str | None = None,
    finish: str | None = None,
    usage: dict | None = None,
    model: str = "tb-served-model-x",
) -> str:
    payload = {
        "id": "chatcmpl-stream",
        "object": "chat.completion.chunk",
        "created": 1_700_000_000,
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


FULL_STREAM = [
    _chunk(content="Hello "),
    _chunk(content="world"),
    _chunk(finish="stop"),
    _chunk(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}),
    "data: [DONE]\n\n",
]


class StreamUpstream:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = lambda request: _sse_response(FULL_STREAM)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def _sse_response(
    chunks: list[str], *, status: int = 200, request_id: str = "tb_req_stream_test"
) -> httpx.Response:
    if status != 200:
        return httpx.Response(
            status, json={"error": {}}, headers={"x-request-id": request_id}
        )
    return httpx.Response(
        status,
        content="".join(chunks).encode(),
        headers={
            "content-type": "text/event-stream",
            "x-request-id": request_id,
        },
    )


@pytest.fixture()
def upstream() -> StreamUpstream:
    stub = StreamUpstream()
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


def _post_stream(client: TestClient, api_key: str, payload: dict | None = None):
    return client.post(
        "/v1/chat/completions",
        json=payload or _payload(),
        headers={"Authorization": f"Bearer {api_key}"},
    )


def test_stream_returns_sse_and_forwards_events(
    client: TestClient, upstream: StreamUpstream
) -> None:
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["x-gateway-request-id"].startswith("gw_")
    assert response.headers["x-upstream-request-id"] == "tb_req_stream_test"
    body = response.text
    assert "Hello " in body and "world" in body
    assert '"total_tokens":12' in body
    assert body.strip().endswith("data: [DONE]")

    sent = json.loads(upstream.requests[0].content)
    assert sent["stream"] is True
    assert "idempotency-key" not in upstream.requests[0].headers


def test_stream_completion_records_usage_once(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    api_key = _developer_key(client)

    assert _post_stream(client, api_key).status_code == 200

    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.stream_status == "completed")
    )
    assert row is not None
    assert row.usage_complete is True
    assert row.served_model == "tb-served-model-x"
    assert row.requested_model == MODEL
    assert row.upstream_request_id == "tb_req_stream_test"

    usage = db_session.scalars(select(UsageRecord)).all()
    assert len(usage) == 1
    assert (usage[0].input_tokens, usage[0].output_tokens, usage[0].total_tokens) == (
        10,
        2,
        12,
    )
    assert usage[0].tenant_id == row.tenant_id
    ledger_types = [
        transaction.transaction_type.value
        for transaction in db_session.scalars(select(Transaction)).all()
    ]
    assert "reservation" in ledger_types
    assert "settlement" in ledger_types
    assert row.billing_status == "settled"
    assert row.developer_charge is not None
    assert usage[0].total_cost is not None


def test_stream_without_usage_is_not_fabricated(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    upstream.handler = lambda request: _sse_response(
        [_chunk(content="partial"), _chunk(finish="stop"), "data: [DONE]\n\n"]
    )
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 200
    row = db_session.scalar(select(ApiRequest))
    assert row.stream_status == "completed"
    assert row.usage_complete is False
    assert row.billing_status == "reconciliation_required"
    assert db_session.scalar(select(func.count()).select_from(UsageRecord)) == 0


def test_zero_balance_streaming_is_rejected(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    assert register(client).status_code == 201
    token = login(client)
    key_response = client.post(
        "/api-keys",
        json={"name": "unfunded", "scopes": ["gateway:invoke"]},
        headers=auth_header(token),
    )
    api_key = key_response.json()["api_key"]

    response = _post_stream(client, api_key)

    assert response.status_code == 402
    assert response.json()["error"]["code"] == "insufficient_balance"
    assert upstream.requests == []
    assert (
        db_session.scalar(select(func.count()).select_from(Transaction)) == 0
    )


def test_stream_settlement_failure_marks_reconciliation(
    client: TestClient,
    upstream: StreamUpstream,
    db_session: Session,
    monkeypatch,
) -> None:
    api_key = _developer_key(client)

    def _fail(*args, **kwargs):
        raise WalletError("simulated settlement failure")

    monkeypatch.setattr("app.services.chat_gateway.wallet_service.settle", _fail)

    response = _post_stream(client, api_key)

    assert response.status_code == 200
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.stream_status == "completed")
    )
    assert row is not None
    assert row.billing_status == "reconciliation_required"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0


def test_final_commit_failure_marks_reconciliation_in_fresh_session(
    client: TestClient,
    upstream: StreamUpstream,
    db_session: Session,
    monkeypatch,
) -> None:
    api_key = _developer_key(client)

    real_factory = sessionmaker(
        bind=db_session.get_bind(), expire_on_commit=False
    )
    state = {"failed": False}

    def flaky_factory():
        session = real_factory()
        if not state["failed"]:
            def failing_commit():
                state["failed"] = True
                raise IntegrityError(
                    "simulated final commit failure", None, None
                )

            session.commit = failing_commit
        return session

    monkeypatch.setattr(
        "app.services.chat_gateway.get_session_factory",
        lambda: flaky_factory,
    )

    response = _post_stream(client, api_key)

    assert response.status_code == 200
    # Billing did not finalize, so [DONE] must be withheld.
    assert "data: [DONE]" not in response.text
    assert "billing_finalization_failed" in response.text

    db_session.rollback()
    row = db_session.scalar(select(ApiRequest))
    assert row.billing_status == "reconciliation_required"

    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0

    transaction_count = db_session.scalar(
        select(func.count()).select_from(Transaction)
    )

    # Idempotent recovery: a repeated marking adds no ledger entries.
    from app.services.chat_gateway import _mark_stream_reconciliation

    _mark_stream_reconciliation(row.request_id)
    db_session.rollback()

    assert (
        db_session.scalar(select(func.count()).select_from(Transaction))
        == transaction_count
    )
    assert (
        db_session.scalar(select(ApiRequest)).billing_status
        == "reconciliation_required"
    )


def test_stream_without_done_is_interrupted(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    upstream.handler = lambda request: _sse_response(
        [_chunk(content="partial"), _chunk(finish="stop")]
    )
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 200
    row = db_session.scalar(select(ApiRequest))
    assert row.stream_status == "interrupted"
    assert row.usage_complete is False
    assert db_session.scalar(select(func.count()).select_from(UsageRecord)) == 0


def test_prestream_upstream_error_is_normal_http_error(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    upstream.handler = lambda request: _sse_response([], status=401)
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "upstream_authentication_error"

    row = db_session.scalar(select(ApiRequest))
    assert row.stream_status == "failed"
    assert row.status_code == 502


def test_midstream_malformed_event_sends_sse_error(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    upstream.handler = lambda request: _sse_response(
        [_chunk(content="started"), "data: not-json\n\n"]
    )
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 200
    assert "started" in response.text
    assert '"error"' in response.text
    assert "not-json" not in response.text

    row = db_session.scalar(select(ApiRequest))
    assert row.stream_status == "failed"
    assert row.error_type == "ProviderResponseError"


def test_streaming_is_rejected_for_model_without_streaming_capability(
    client: TestClient, upstream: StreamUpstream, db_session: Session
) -> None:
    from app.models import Model

    model = db_session.scalar(select(Model).where(Model.model_name == MODEL))
    model.capabilities = ["chat"]
    model.supports_streaming = False
    db_session.commit()
    api_key = _developer_key(client)

    response = _post_stream(client, api_key)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "model_streaming_unsupported"
    assert upstream.requests == []


class BlockingProvider(BaseProvider):
    provider_name = "top_billing"
    provider_kind = ProviderKind.LIVE
    supports_streaming = True

    def __init__(self, release: threading.Event) -> None:
        self.release = release
        self.timed_out = False

    async def generate(self, request):
        raise ProviderInvalidRequest("not used", provider=self.provider_name)

    async def generate_stream(self, request):
        yield ProviderStreamEvent(
            type=StreamEventType.DELTA,
            model="tb-served-model-x",
            raw={"choices": [{"delta": {"content": "first"}}]},
        )
        for _ in range(500):
            if self.release.is_set():
                break
            await asyncio.sleep(0.01)
        self.timed_out = not self.release.is_set()
        yield ProviderStreamEvent(
            type=StreamEventType.DELTA,
            model="tb-served-model-x",
            raw={"choices": [{"delta": {"content": "second"}}]},
        )
        yield ProviderStreamEvent(type=StreamEventType.DONE)


def test_first_event_arrives_before_provider_finishes(client: TestClient) -> None:
    release = threading.Event()
    provider = BlockingProvider(release)
    app.dependency_overrides[get_provider_registry] = lambda: ProviderRegistry(
        [provider]
    )
    api_key = _developer_key(client)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json=_payload(),
        headers={"Authorization": f"Bearer {api_key}"},
    ) as response:
        assert response.status_code == 200
        lines = response.iter_lines()
        first = next(lines)
        assert "first" in first
        # The provider is still waiting: the client already has the first event.
        assert provider.timed_out is False
        release.set()
        remaining = list(lines)

    assert provider.timed_out is False
    assert any("second" in line for line in remaining)


@pytest.mark.anyio
async def test_client_disconnect_marks_request_interrupted(
    db_session: Session,
) -> None:
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )
    wallet_service.ensure_wallet(db_session, tenant.id)
    wallet_service.credit(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant.id}",
    )

    async def blocking_events():
        yield ProviderStreamEvent(
            type=StreamEventType.DELTA, raw={"choices": [{"delta": {"content": "x"}}]}
        )
        await asyncio.Event().wait()

    class StubEngine:
        def resolve_candidates(self, **kwargs):
            from types import SimpleNamespace

            return [SimpleNamespace(model=model, provider=provider)]

        async def open_stream(self, **kwargs):
            return RouteStream(
                events=blocking_events(),
                strategy="priority",
                provider="top_billing",
                model=MODEL,
            )

    context = ApiKeyContext(
        tenant_id=tenant.id,
        user_id=user.id,
        api_key_id=api_key.id,
        scopes=frozenset({"gateway:invoke"}),
    )
    payload = ChatCompletionAPIRequest(
        model=MODEL,
        messages=[{"role": "user", "content": "Hi"}],
        stream=True,
    )

    outcome = await handle_chat_completion_stream(
        db=db_session,
        context=context,
        payload=payload,
        routing_engine=StubEngine(),
        gateway_request_id="gw_disconnect_test",
    )
    assert await anext(outcome.events)
    await outcome.events.aclose()

    db_session.rollback()
    row = db_session.scalar(
        select(ApiRequest).where(ApiRequest.request_id == "gw_disconnect_test")
    )
    assert row is not None
    assert row.stream_status == "interrupted"
    assert row.usage_complete is False
    assert row.billing_status == "reconciliation_required"
    assert db_session.scalar(select(func.count()).select_from(UsageRecord)) == 0
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0


@pytest.mark.anyio
async def test_disconnect_finalizes_even_when_upstream_close_hangs(
    db_session: Session,
) -> None:
    """Regression: client-disconnect cancellation must not skip finalization.

    Live verification showed the stream finally-block awaited
    ``route.events.aclose()`` BEFORE finalizing; when upstream close hangs
    (or is re-cancelled), the request stayed reserved/started forever and
    never reached reconciliation_required. Finalization is synchronous and
    must happen first; upstream close is best-effort afterwards.
    """
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )
    wallet_service.ensure_wallet(db_session, tenant.id)
    wallet_service.credit(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant.id}",
    )

    class HangingCloseStream:
        """Yields one event, then blocks; aclose() never returns."""

        def __init__(self) -> None:
            self._gen = self._make()

        async def _make(self):
            yield ProviderStreamEvent(
                type=StreamEventType.DELTA,
                raw={"choices": [{"delta": {"content": "x"}}]},
            )
            await asyncio.Event().wait()
            yield ProviderStreamEvent(type=StreamEventType.DONE)  # unreachable

        def __aiter__(self):
            return self._gen

        async def __anext__(self):
            return await self._gen.__anext__()

        async def aclose(self) -> None:
            await asyncio.Event().wait()

    class StubEngine:
        def resolve_candidates(self, **kwargs):
            from types import SimpleNamespace

            return [SimpleNamespace(model=model, provider=provider)]

        async def open_stream(self, **kwargs):
            return RouteStream(
                events=HangingCloseStream(),
                strategy="priority",
                provider="top_billing",
                model=MODEL,
            )

    context = ApiKeyContext(
        tenant_id=tenant.id,
        user_id=user.id,
        api_key_id=api_key.id,
        scopes=frozenset({"gateway:invoke"}),
    )
    payload = ChatCompletionAPIRequest(
        model=MODEL,
        messages=[{"role": "user", "content": "Hi"}],
        stream=True,
    )
    outcome = await handle_chat_completion_stream(
        db=db_session,
        context=context,
        payload=payload,
        routing_engine=StubEngine(),
        gateway_request_id="gw_disconnect_hanging_close",
    )
    assert await anext(outcome.events)

    async def consume_rest() -> None:
        async for _ in outcome.events:
            pass

    task = asyncio.ensure_future(consume_rest())
    await asyncio.sleep(0.2)  # consumer is now blocked on the upstream
    task.cancel()  # simulate abrupt client disconnect (uvicorn cancellation)
    try:
        # Old behavior: finally awaits the hanging aclose first, so this
        # times out and the row is never finalized.
        await asyncio.wait_for(asyncio.shield(task), timeout=15)
    except asyncio.CancelledError:
        pass  # expected: the consumer task was cancelled (disconnect)
    except TimeoutError:
        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=5)
        except asyncio.CancelledError:
            pass

    db_session.rollback()
    row = db_session.scalar(
        select(ApiRequest).where(
            ApiRequest.request_id == "gw_disconnect_hanging_close"
        )
    )
    assert row is not None
    assert row.stream_status == "interrupted"
    assert row.billing_status == "reconciliation_required"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0


def test_usage_event_with_content_still_forwards_content() -> None:
    """Regression: Gemini attaches usageMetadata to content-bearing chunks.

    Clearing ``choices`` for every usage event dropped streamed content.
    Content-bearing usage events must forward both delta and usage; pure
    usage-only events keep the OpenAI ``choices: []`` shape.
    """
    from app.providers.base import ProviderUsage

    usage = ProviderUsage(input_tokens=8, output_tokens=3, total_tokens=11)
    with_content = _format_stream_event(
        ProviderStreamEvent(
            type=StreamEventType.USAGE,
            model="gemini-2.5-flash",
            content="Hi there!",
            usage=usage,
        )
    )
    assert '"content":"Hi there!"' in with_content
    assert '"usage"' in with_content
    assert '"prompt_tokens":8' in with_content

    usage_only = _format_stream_event(
        ProviderStreamEvent(
            type=StreamEventType.USAGE,
            model="tb-model",
            usage=usage,
        )
    )
    assert '"choices":[]' in usage_only
    assert '"prompt_tokens":8' in usage_only


@pytest.mark.anyio
async def test_disconnect_polling_finalizes_without_cancellation(
    db_session: Session,
) -> None:
    """Regression: abrupt disconnect must finalize even without cancellation.

    Starlette's StreamingResponse (ASGI >= 2.4 path) has no disconnect
    listener and abandons the body iterator when send fails, so the
    generator finally-block may never run. The gateway polls
    is_disconnected while awaiting upstream events instead: when the client
    disappears mid-stream, consumption ends and the request is finalized
    as interrupted/reconciliation_required with the hold preserved.
    """
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )
    wallet_service.ensure_wallet(db_session, tenant.id)
    wallet_service.credit(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant.id}",
    )

    async def blocking_events():
        yield ProviderStreamEvent(
            type=StreamEventType.DELTA,
            raw={"choices": [{"delta": {"content": "x"}}]},
        )
        await asyncio.Event().wait()

    class StubEngine:
        def resolve_candidates(self, **kwargs):
            from types import SimpleNamespace

            return [SimpleNamespace(model=model, provider=provider)]

        async def open_stream(self, **kwargs):
            return RouteStream(
                events=blocking_events(),
                strategy="priority",
                provider="top_billing",
                model=MODEL,
            )

    gone = {"value": False}

    async def is_disconnected() -> bool:
        return gone["value"]

    context = ApiKeyContext(
        tenant_id=tenant.id,
        user_id=user.id,
        api_key_id=api_key.id,
        scopes=frozenset({"gateway:invoke"}),
    )
    payload = ChatCompletionAPIRequest(
        model=MODEL,
        messages=[{"role": "user", "content": "Hi"}],
        stream=True,
    )
    outcome = await handle_chat_completion_stream(
        db=db_session,
        context=context,
        payload=payload,
        routing_engine=StubEngine(),
        gateway_request_id="gw_disconnect_polling",
        is_disconnected=is_disconnected,
    )
    assert await anext(outcome.events)
    gone["value"] = True  # client vanishes while upstream is blocked

    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(anext(outcome.events), timeout=10)

    db_session.rollback()
    row = db_session.scalar(
        select(ApiRequest).where(
            ApiRequest.request_id == "gw_disconnect_polling"
        )
    )
    assert row is not None
    assert row.stream_status == "interrupted"
    assert row.billing_status == "reconciliation_required"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0


@pytest.mark.anyio
async def test_abandoned_stream_is_finalized_by_disconnect_watchdog(
    db_session: Session,
) -> None:
    """Regression: Starlette abandons the body iterator on send failure.

    When the consumer simply stops (send raised OSError upstream of us),
    nobody resumes or closes the gateway generator, so without a watchdog
    its finally-block — and thus billing finalization — never runs and the
    request stays reserved/started forever. The watchdog polls
    is_disconnected and closes the inner generator, forcing finalization.
    """
    tenant = create_tenant(db_session)
    user = create_user(db_session, tenant)
    api_key = create_api_key(db_session, tenant)
    provider = create_provider(db_session)
    model = create_model(db_session, provider, model_name=MODEL)
    db_session.commit()
    configure_model_price(
        db_session,
        model_id=model.id,
        input_price_per_million=Decimal("10"),
        output_price_per_million=Decimal("20"),
    )
    wallet_service.ensure_wallet(db_session, tenant.id)
    wallet_service.credit(
        db_session,
        tenant_id=tenant.id,
        amount=Decimal("100"),
        reason="test funding",
        operation_id=f"fund-{tenant.id}",
    )

    async def blocking_events():
        yield ProviderStreamEvent(
            type=StreamEventType.DELTA,
            raw={"choices": [{"delta": {"content": "x"}}]},
        )
        await asyncio.Event().wait()

    class StubEngine:
        def resolve_candidates(self, **kwargs):
            from types import SimpleNamespace

            return [SimpleNamespace(model=model, provider=provider)]

        async def open_stream(self, **kwargs):
            return RouteStream(
                events=blocking_events(),
                strategy="priority",
                provider="top_billing",
                model=MODEL,
            )

    gone = {"value": False}

    async def is_disconnected() -> bool:
        return gone["value"]

    context = ApiKeyContext(
        tenant_id=tenant.id,
        user_id=user.id,
        api_key_id=api_key.id,
        scopes=frozenset({"gateway:invoke"}),
    )
    payload = ChatCompletionAPIRequest(
        model=MODEL,
        messages=[{"role": "user", "content": "Hi"}],
        stream=True,
    )
    outcome = await handle_chat_completion_stream(
        db=db_session,
        context=context,
        payload=payload,
        routing_engine=StubEngine(),
        gateway_request_id="gw_disconnect_watchdog",
        is_disconnected=is_disconnected,
    )
    assert await anext(outcome.events)
    gone["value"] = True
    # Consumer abandons the iterator (no anext, no aclose): the watchdog
    # must close the inner generator and finalize within a couple seconds.
    await asyncio.sleep(2.0)

    db_session.rollback()
    row = db_session.scalar(
        select(ApiRequest).where(
            ApiRequest.request_id == "gw_disconnect_watchdog"
        )
    )
    assert row is not None
    assert row.stream_status == "interrupted"
    assert row.billing_status == "reconciliation_required"
    wallet = db_session.scalar(select(Wallet))
    db_session.refresh(wallet)
    assert wallet.reserved_balance > 0

    with pytest.raises(StopAsyncIteration):
        await anext(outcome.events)
