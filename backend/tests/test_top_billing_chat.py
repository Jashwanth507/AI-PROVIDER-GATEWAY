"""Mocked tests for Top Billing chat completions. No live requests are made."""

import json

import httpx
import pytest

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import (
    TopBillingAPIError,
    TopBillingAuthenticationError,
    TopBillingInsufficientCreditError,
    TopBillingInvalidResponseError,
    TopBillingModelNotFoundError,
    TopBillingPermissionError,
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
MODEL = "tb-qwen-3-8-flash"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def make_client(handler, api_key: str = TEST_KEY) -> TopBillingClient:
    return TopBillingClient(
        api_key=api_key,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )


def chat_request(*, stream: bool = False) -> ChatCompletionRequest:
    return ChatCompletionRequest(
        model=MODEL,
        messages=[ChatMessage(role="user", content="Reply with exactly OK.")],
        max_completion_tokens=8,
        stream=stream,
    )


def completion_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "OK"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": 1,
                "total_tokens": 13,
                "prompt_tokens_details": {"cached_tokens": 0},
            },
        },
        headers={
            "x-request-id": "req-chat-1",
            "x-ratelimit-limit-requests": "60",
            "x-ratelimit-remaining-requests": "59",
            "x-ratelimit-reset-requests": "1s",
        },
    )


async def test_chat_completion_success() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return completion_response()

    async with make_client(handler) as client:
        result = await client.create_chat_completion(chat_request())

    request = captured["request"]
    assert request.method == "POST"
    assert request.url.path == "/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
    assert request.headers["content-type"] == "application/json"

    assert result.id == "chatcmpl-test"
    assert result.model == MODEL
    assert result.content == "OK"
    assert result.finish_reason == "stop"
    assert result.usage is not None
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 1
    assert result.usage.total_tokens == 13
    assert result.request_id == "req-chat-1"
    assert result.metadata["x-ratelimit-remaining-requests"] == "59"


async def test_idempotency_key_header() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return completion_response()

    async with make_client(handler) as client:
        await client.create_chat_completion(
            chat_request(), idempotency_key="idem-123"
        )
        assert captured["request"].headers["idempotency-key"] == "idem-123"

        await client.create_chat_completion(chat_request())
        assert "idempotency-key" not in captured["request"].headers


async def test_idempotency_key_rejected_for_streaming() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    async with make_client(handler) as client:
        with pytest.raises(ValueError):
            await client.create_chat_completion(
                chat_request(stream=True), idempotency_key="idem-123"
            )


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (400, TopBillingAPIError),
        (401, TopBillingAuthenticationError),
        (402, TopBillingInsufficientCreditError),
        (403, TopBillingPermissionError),
        (404, TopBillingModelNotFoundError),
        (429, TopBillingRateLimitError),
        (500, TopBillingServerError),
    ],
)
async def test_chat_error_responses(
    status_code: int, expected_error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            json={"error": {"message": "provider detail"}},
            headers={"x-request-id": "req-chat-error"},
        )

    async with make_client(handler) as client:
        with pytest.raises(expected_error) as exc_info:
            await client.create_chat_completion(chat_request())

    assert exc_info.value.status_code == status_code  # type: ignore[attr-defined]
    assert exc_info.value.request_id == "req-chat-error"  # type: ignore[attr-defined]


async def test_chat_timeout_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    async with make_client(handler) as client:
        with pytest.raises(TopBillingTimeoutError):
            await client.create_chat_completion(chat_request())


async def test_chat_malformed_json_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    async with make_client(handler) as client:
        with pytest.raises(TopBillingInvalidResponseError):
            await client.create_chat_completion(chat_request())


async def test_chat_malformed_schema_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "x", "model": MODEL, "choices": []})

    async with make_client(handler) as client:
        with pytest.raises(TopBillingInvalidResponseError):
            await client.create_chat_completion(chat_request())


async def test_chat_secret_is_redacted() -> None:
    sentinel = "tb_sentinel_chat_secret"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = make_client(handler, api_key=sentinel)
    try:
        with pytest.raises(TopBillingTimeoutError) as exc_info:
            await client.create_chat_completion(chat_request())
    finally:
        await client.aclose()

    assert sentinel not in str(exc_info.value)
    assert sentinel not in repr(exc_info.value)
    assert sentinel not in repr(client)


async def test_streaming_is_aggregated() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        body = "\n\n".join(
            [
                'data: {"id":"chatcmpl-stream","model":"tb-qwen-3-8-flash","choices":[{"delta":{"content":"O"},"finish_reason":null}]}',
                'data: {"id":"chatcmpl-stream","model":"tb-qwen-3-8-flash","choices":[{"delta":{"content":"K"},"finish_reason":"stop"}]}',
                'data: {"id":"chatcmpl-stream","model":"tb-qwen-3-8-flash","choices":[],"usage":{"prompt_tokens":12,"completion_tokens":2,"total_tokens":14}}',
                "data: [DONE]",
            ]
        )
        return httpx.Response(
            200,
            content=body.encode(),
            headers={
                "content-type": "text/event-stream",
                "x-request-id": "req-stream-1",
            },
        )

    async with make_client(handler) as client:
        result = await client.create_chat_completion(chat_request(stream=True))

    assert result.content == "OK"
    assert result.finish_reason == "stop"
    assert result.usage is not None
    assert result.usage.total_tokens == 14
    assert result.request_id == "req-stream-1"

    sent_body = json.loads(captured["request"].content)
    assert sent_body["stream"] is True
    assert sent_body["stream_options"] == {"include_usage": True}
