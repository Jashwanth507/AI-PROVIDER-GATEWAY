"""Anthropic adapter tests (mocked HTTP, no paid calls)."""

import json

import httpx
import pytest

from app.providers.anthropic import AnthropicProvider
from app.providers.base import ProviderMessage, ProviderRequest, StreamEventType
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)

pytestmark = pytest.mark.anyio

FAKE_KEY = "sk-ant-test-not-real"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def _provider(handler) -> AnthropicProvider:
    return AnthropicProvider(
        api_key=FAKE_KEY,
        base_url="https://api.anthropic.test/v1",
        transport=httpx.MockTransport(handler),
        api_version="2023-06-01",
    )


def _request(**overrides) -> ProviderRequest:
    values = {
        "model": "claude-test",
        "messages": [
            ProviderMessage(role="system", content="Be brief."),
            ProviderMessage(role="user", content="Hello"),
        ],
        "max_completion_tokens": 16,
        "temperature": 0.2,
    }
    values.update(overrides)
    return ProviderRequest(**values)


def _message_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_123",
            "type": "message",
            "role": "assistant",
            "model": "claude-served",
            "content": [{"type": "text", "text": "OK"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 2},
        },
        headers={"request-id": "anth-req-1"},
    )


async def test_anthropic_non_streaming_success() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return _message_response()

    result = await _provider(handler).generate(_request())

    sent = captured["request"]
    assert sent.url.path == "/v1/messages"
    assert sent.headers["x-api-key"] == FAKE_KEY
    assert sent.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(sent.content)
    assert body["system"] == "Be brief."
    assert body["messages"] == [{"role": "user", "content": "Hello"}]
    assert body["max_tokens"] == 16
    assert body["stream"] is False

    assert result.id == "msg_123"
    assert result.model == "claude-served"
    assert result.choices[0].message.content == "OK"
    assert result.usage is not None
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (10, 2, 12)
    assert result.upstream_request_id == "anth-req-1"


async def test_anthropic_missing_key() -> None:
    provider = AnthropicProvider(api_key="")

    assert provider.is_configured() is False
    with pytest.raises(ProviderNotConfigured):
        await provider.generate(_request())


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (401, ProviderAuthenticationError),
        (429, ProviderRateLimitError),
    ],
)
async def test_anthropic_error_statuses(
    status_code: int, expected_error: type[Exception]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            json={"type": "error", "error": {"type": "x"}},
            headers={"request-id": "anth-req-err"},
        )

    with pytest.raises(expected_error):
        await _provider(handler).generate(_request())


async def test_anthropic_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(ProviderTimeoutError):
        await _provider(handler).generate(_request())


STREAM_BODY = (
    'event: message_start\n'
    'data: {"type":"message_start","message":{"id":"msg_stream","model":"claude-served","usage":{"input_tokens":10,"output_tokens":1}}}\n\n'
    'event: content_block_delta\n'
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hel"}}\n\n'
    'event: content_block_delta\n'
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"lo"}}\n\n'
    'event: message_delta\n'
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":3}}\n\n'
    'event: message_stop\n'
    'data: {"type":"message_stop"}\n\n'
)


async def test_anthropic_streaming_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=STREAM_BODY.encode(),
            headers={"content-type": "text/event-stream"},
        )

    events = [
        event async for event in _provider(handler).generate_stream(_request())
    ]

    assert events[0].type is StreamEventType.START
    assert events[0].response_id == "msg_stream"
    assert [event.content for event in events if event.content] == ["Hel", "lo"]

    finish = next(event for event in events if event.type is StreamEventType.FINISH)
    assert finish.finish_reason == "end_turn"
    assert finish.usage is not None
    assert (finish.usage.input_tokens, finish.usage.output_tokens, finish.usage.total_tokens) == (10, 3, 13)

    assert events[-1].type is StreamEventType.DONE
    assert all(event.raw is None for event in events)


async def test_anthropic_streaming_malformed_event() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: not-json\n\n")

    with pytest.raises(ProviderResponseError):
        async for _event in _provider(handler).generate_stream(_request()):
            pass
