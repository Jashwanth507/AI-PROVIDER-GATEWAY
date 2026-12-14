"""Top Billing incremental streaming client tests (mocked HTTP only)."""

import json

import httpx
import pytest

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import (
    TopBillingAuthenticationError,
    TopBillingConnectionError,
    TopBillingInsufficientCreditError,
    TopBillingRateLimitError,
    TopBillingServerError,
    TopBillingTimeoutError,
)
from app.integrations.top_billing.schemas import (
    ChatCompletionRequest,
    ChatMessage,
)

pytestmark = pytest.mark.anyio

TEST_KEY = "tb_test_key_not_a_real_secret"

CHUNKS = [
    'data: {"id":"c1","model":"tb-served","choices":[{"delta":{"role":"assistant"}}]}\n\n',
    ": keep-alive\n\n",
    'data: {"id":"c1","model":"tb-served","choices":[{"delta":{"content":"Hello"}}]}\n\n',
    'data: {"id":"c1","model":"tb-served","choices":[{"delta":{},"finish_reason":"stop"}]}\n\n',
    'data: {"id":"c1","model":"tb-served","choices":[],"usage":{"prompt_tokens":10,"completion_tokens":2,"total_tokens":12}}\n\n',
    "data: [DONE]\n\n",
]


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


class ChunkedStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks
        self.pulled = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self._chunks:
            self.pulled += 1
            yield chunk.encode()

    async def aclose(self) -> None:
        self.closed = True


class FailingStream(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self):
        yield b'data: {"id":"c1","choices":[{"delta":{"content":"partial"}}]}\n\n'
        raise httpx.ReadError("connection dropped")

    async def aclose(self) -> None:
        self.closed = True


def _client(handler) -> TopBillingClient:
    return TopBillingClient(
        api_key=TEST_KEY,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )


def _request() -> ChatCompletionRequest:
    return ChatCompletionRequest(
        model="tb-qwen-3-8-flash",
        messages=[ChatMessage(role="user", content="hi")],
        max_completion_tokens=8,
    )


def _sse_response(stream, request_id: str = "tb_req_stream_1") -> httpx.Response:
    return httpx.Response(
        200,
        stream=stream,
        headers={
            "content-type": "text/event-stream",
            "x-request-id": request_id,
        },
    )


async def test_stream_request_and_incremental_iteration() -> None:
    captured: dict[str, httpx.Request] = {}
    stream = ChunkedStream(CHUNKS)

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return _sse_response(stream)

    client = _client(handler)
    try:
        events = []
        generator = client.stream_chat_completion(_request())

        first = await anext(generator)
        # Only the first upstream chunk was pulled: nothing is aggregated.
        assert stream.pulled == 1
        events.append(first)

        async for event in generator:
            events.append(event)
    finally:
        await client.aclose()

    request = captured["request"]
    assert request.method == "POST"
    assert request.url.path == "/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
    assert "idempotency-key" not in request.headers

    sent = json.loads(request.content)
    assert sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True}

    data = [event.sse.data for event in events if event.sse.data]
    assert data[0].startswith('{"id":"c1"')
    assert data[-1] == "[DONE]"
    assert any(event.sse.comment == "keep-alive" for event in events)
    assert all(event.request_id == "tb_req_stream_1" for event in events)
    assert stream.closed is True


async def test_early_close_releases_the_upstream_stream() -> None:
    stream = ChunkedStream(CHUNKS)
    client = _client(lambda request: _sse_response(stream))
    try:
        generator = client.stream_chat_completion(_request())
        await anext(generator)
        await generator.aclose()
    finally:
        await client.aclose()

    assert stream.closed is True


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (401, TopBillingAuthenticationError),
        (402, TopBillingInsufficientCreditError),
        (429, TopBillingRateLimitError),
        (500, TopBillingServerError),
    ],
)
async def test_stream_error_statuses(
    status_code: int, expected_error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"x-request-id": "tb_req_err"}
        if status_code == 429:
            headers["retry-after"] = "4"
        return httpx.Response(status_code, json={"error": {}}, headers=headers)

    client = _client(handler)
    try:
        with pytest.raises(expected_error):
            async for _event in client.stream_chat_completion(_request()):
                pass
    finally:
        await client.aclose()


async def test_stream_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = _client(handler)
    try:
        with pytest.raises(TopBillingTimeoutError):
            async for _event in client.stream_chat_completion(_request()):
                pass
    finally:
        await client.aclose()


async def test_midstream_failure_propagates_and_closes() -> None:
    stream = FailingStream()
    client = _client(lambda request: _sse_response(stream))
    received = []
    try:
        with pytest.raises(TopBillingConnectionError):
            async for event in client.stream_chat_completion(_request()):
                received.append(event)
    finally:
        await client.aclose()

    assert len(received) == 1
    assert stream.closed is True


async def test_secret_redaction() -> None:
    sentinel = "tb_sentinel_stream_secret"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = TopBillingClient(
        api_key=sentinel,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(TopBillingTimeoutError) as exc_info:
            async for _event in client.stream_chat_completion(_request()):
                pass
    finally:
        await client.aclose()

    assert sentinel not in str(exc_info.value)
    assert sentinel not in repr(exc_info.value)
    assert sentinel not in repr(client)
