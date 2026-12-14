"""Gemini adapter tests using mocked HTTP only (no live Gemini calls)."""

import json

import httpx
import pytest

from app.providers.base import (
    ChatContentPart,
    ProviderMessage,
    ProviderRequest,
    StreamEventType,
)
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderInvalidRequest,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from app.providers.gemini import GeminiProvider

pytestmark = pytest.mark.anyio

FAKE_KEY = "gemini_test_key_not_real"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def request(**overrides) -> ProviderRequest:
    values = {
        "model": "gemini-test-model",
        "messages": [ProviderMessage(role="user", content="Hello")],
        "max_completion_tokens": 8,
        "temperature": 0.2,
    }
    values.update(overrides)
    return ProviderRequest(**values)


async def test_configured_adapter_with_mocked_response() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["request"] = req
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "OK"}],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 5,
                    "candidatesTokenCount": 2,
                    "totalTokenCount": 7,
                },
                "modelVersion": "gemini-served-version",
                "responseId": "resp-123",
            },
        )

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    result = await provider.generate(request())

    sent = captured["request"]
    assert sent.headers["x-goog-api-key"] == FAKE_KEY
    assert sent.url.path == "/v1beta/models/gemini-test-model:generateContent"
    body = json.loads(sent.content)
    assert body["contents"] == [
        {"role": "user", "parts": [{"text": "Hello"}]}
    ]
    assert body["generationConfig"] == {
        "temperature": 0.2,
        "maxOutputTokens": 8,
    }

    assert result.id == "resp-123"
    assert result.model == "gemini-served-version"
    assert result.choices[0].message.content == "OK"
    assert result.finish_reason == "STOP"
    assert result.provider == "gemini"
    assert result.usage is not None
    assert (
        result.usage.input_tokens,
        result.usage.output_tokens,
        result.usage.total_tokens,
    ) == (5, 2, 7)


async def test_missing_credential() -> None:
    provider = GeminiProvider(api_key="")

    assert provider.is_configured() is False
    with pytest.raises(ProviderNotConfigured):
        await provider.generate(request())


async def test_invalid_credential_api_key_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "API key not valid. Please pass a valid API key."}},
        )

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderAuthenticationError):
        await provider.generate(request())


async def test_invalid_credential_403() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "forbidden"}})

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderAuthenticationError):
        await provider.generate(request())


async def test_rate_limit() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, json={"error": {}}, headers={"retry-after": "3"}
        )

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderRateLimitError) as exc_info:
        await provider.generate(request())

    assert exc_info.value.retry_after == "3"


async def test_timeout() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderTimeoutError):
        await provider.generate(request())


async def test_invalid_json_response() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderResponseError):
        await provider.generate(request())


async def test_non_text_content_is_rejected() -> None:
    provider = GeminiProvider(api_key=FAKE_KEY)

    with pytest.raises(ProviderInvalidRequest):
        await provider.generate(
            request(
                messages=[
                    ProviderMessage(
                        role="user",
                        content=[
                            ChatContentPart(
                                type="image_url",
                                image_url={"url": "https://example.test/x.png"},
                            )
                        ],
                    )
                ]
            )
        )


STREAM_BODY = (
    'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}],'
    '"modelVersion":"gemini-served","responseId":"resp-s"}\n\n'
    'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]},"finishReason":"STOP"}],'
    '"usageMetadata":{"promptTokenCount":4,"candidatesTokenCount":2,"totalTokenCount":6},'
    '"modelVersion":"gemini-served","responseId":"resp-s"}\n\n'
)


class TrackingStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk.encode()

    async def aclose(self) -> None:
        self.closed = True


async def test_streaming_gemini_mocked() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["request"] = req
        return httpx.Response(
            200,
            content=STREAM_BODY.encode(),
            headers={
                "content-type": "text/event-stream",
                "x-request-id": "gemini-req-1",
            },
        )

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    events = [event async for event in provider.generate_stream(request())]

    sent = captured["request"]
    assert sent.method == "POST"
    assert (
        sent.url.path
        == "/v1beta/models/gemini-test-model:streamGenerateContent"
    )
    assert sent.url.params["alt"] == "sse"
    assert sent.headers["x-goog-api-key"] == FAKE_KEY

    assert events[0].content == "Hel"
    assert events[1].content == "lo"
    assert events[1].finish_reason == "STOP"
    assert events[1].usage is not None
    assert events[1].usage.total_tokens == 6
    assert events[-1].type is StreamEventType.DONE
    assert all(event.raw is None for event in events)
    assert all(
        event.upstream_request_id == "gemini-req-1" for event in events
    )


async def test_streaming_without_key() -> None:
    provider = GeminiProvider(api_key="")

    with pytest.raises(ProviderNotConfigured):
        async for _event in provider.generate_stream(request()):
            pass


async def test_streaming_rate_limit() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {}}, headers={"retry-after": "2"})

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderRateLimitError):
        async for _event in provider.generate_stream(request()):
            pass


async def test_streaming_timeout() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderTimeoutError):
        async for _event in provider.generate_stream(request()):
            pass


async def test_streaming_malformed_chunk() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: not-json\n\n")

    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderResponseError):
        async for _event in provider.generate_stream(request()):
            pass


async def test_streaming_early_close_releases_upstream() -> None:
    stream = TrackingStream([STREAM_BODY])
    provider = GeminiProvider(
        api_key=FAKE_KEY,
        base_url="https://example.test/v1beta",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                stream=stream,
                headers={"content-type": "text/event-stream"},
            )
        ),
    )

    generator = provider.generate_stream(request())
    await anext(generator)
    await generator.aclose()

    assert stream.closed is True
