"""OpenAI adapter tests (mocked HTTP, no paid calls)."""

import json

import httpx
import pytest

from app.providers.base import ProviderMessage, ProviderRequest, StreamEventType
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderModelNotFound,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.openai import OpenAIProvider

pytestmark = pytest.mark.anyio

FAKE_KEY = "sk-test-not-real"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def _provider(handler) -> OpenAIProvider:
    return OpenAIProvider(
        api_key=FAKE_KEY,
        base_url="https://api.openai.test/v1",
        transport=httpx.MockTransport(handler),
    )


def _request(**overrides) -> ProviderRequest:
    values = {
        "model": "gpt-test",
        "messages": [ProviderMessage(role="user", content="Hello")],
        "max_completion_tokens": 8,
        "temperature": 0.1,
    }
    values.update(overrides)
    return ProviderRequest(**values)


def _completion_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-oai",
            "created": 1_700_000_000,
            "model": "gpt-served",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "OK"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 5,
                "completion_tokens": 2,
                "total_tokens": 7,
            },
        },
        headers={
            "x-request-id": "oai-req-1",
            "x-ratelimit-remaining-requests": "99",
        },
    )


async def test_openai_non_streaming_success() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return _completion_response()

    result = await _provider(handler).generate(_request())

    sent = captured["request"]
    assert sent.method == "POST"
    assert sent.url.path == "/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {FAKE_KEY}"
    body = json.loads(sent.content)
    assert body["model"] == "gpt-test"
    assert body["messages"] == [{"role": "user", "content": "Hello"}]
    assert body["max_completion_tokens"] == 8
    assert body["stream"] is False

    assert result.id == "chatcmpl-oai"
    assert result.model == "gpt-served"
    assert result.choices[0].message.content == "OK"
    assert result.usage is not None
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (5, 2, 7)
    assert result.upstream_request_id == "oai-req-1"
    assert result.metadata["x-ratelimit-remaining-requests"] == "99"


async def test_openai_missing_key() -> None:
    provider = OpenAIProvider(api_key="")

    assert provider.is_configured() is False
    with pytest.raises(ProviderNotConfigured):
        await provider.generate(_request())


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (401, ProviderAuthenticationError),
        (404, ProviderModelNotFound),
        (429, ProviderRateLimitError),
        (500, ProviderUnavailableError),
    ],
)
async def test_openai_error_statuses(
    status_code: int, expected_error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"x-request-id": "oai-req-err"}
        if status_code == 429:
            headers["retry-after"] = "3"
        return httpx.Response(status_code, json={"error": {}}, headers=headers)

    with pytest.raises(expected_error):
        await _provider(handler).generate(_request())


async def test_openai_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(ProviderTimeoutError):
        await _provider(handler).generate(_request())


STREAM_BODY = (
    'data: {"id":"c1","created":1700000000,"model":"gpt-served","choices":[{"delta":{"role":"assistant"}}]}\n\n'
    'data: {"id":"c1","created":1700000000,"model":"gpt-served","choices":[{"delta":{"content":"Hel"}}]}\n\n'
    'data: {"id":"c1","created":1700000000,"model":"gpt-served","choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}]}\n\n'
    'data: {"id":"c1","created":1700000000,"model":"gpt-served","choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}\n\n'
    "data: [DONE]\n\n"
)


async def test_openai_streaming_success() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(
            200,
            content=STREAM_BODY.encode(),
            headers={"content-type": "text/event-stream"},
        )

    events = [
        event async for event in _provider(handler).generate_stream(_request())
    ]

    body = json.loads(captured["request"].content)
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}

    assert [event.content for event in events if event.content] == ["Hel", "lo"]
    assert events[-2].usage is not None
    assert events[-2].usage.total_tokens == 7
    assert events[-1].type is StreamEventType.DONE
