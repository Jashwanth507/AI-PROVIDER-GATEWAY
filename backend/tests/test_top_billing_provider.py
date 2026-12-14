"""Top Billing adapter tests: wrapping, mapping and error translation."""

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.integrations.top_billing.client import TopBillingClient
from app.providers.base import ProviderKind, ProviderMessage, ProviderRequest
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderInvalidRequest,
    ProviderModelNotFound,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.topbilling import TopBillingProvider

pytestmark = pytest.mark.anyio

TEST_KEY = "tb_test_key_not_a_real_secret"
MODEL = "tb-qwen-3-8-flash"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def make_provider(handler) -> tuple[TopBillingProvider, TopBillingClient]:
    client = TopBillingClient(
        api_key=TEST_KEY,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    return TopBillingProvider(client), client


def provider_request(**overrides) -> ProviderRequest:
    values = {
        "model": MODEL,
        "messages": [ProviderMessage(role="user", content="Hello")],
        "max_completion_tokens": 8,
        "temperature": 0.2,
        "idempotency_key": "idem-1",
    }
    values.update(overrides)
    return ProviderRequest(**values)


def completion_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-abc",
            "created": 1_700_000_123,
            "model": "tb-served-model-x",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "OK"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 4,
                "total_tokens": 14,
            },
        },
        headers={
            "x-request-id": "tb_req_adapter_1",
            "x-ratelimit-remaining-requests": "8",
        },
    )


async def test_adapter_wraps_existing_client() -> None:
    provider, client = make_provider(lambda request: completion_response())

    assert provider.client is client
    assert provider.provider_name == "top_billing"
    assert provider.provider_kind == ProviderKind.LIVE
    assert provider.supports_streaming is True
    assert hasattr(provider, "generate_stream")
    await client.aclose()


async def test_request_and_response_mapping() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return completion_response()

    provider, client = make_provider(handler)
    try:
        result = await provider.generate(provider_request())
    finally:
        await client.aclose()

    forwarded = captured["request"]
    assert forwarded.url.path == "/v1/chat/completions"
    assert forwarded.headers["idempotency-key"] == "idem-1"
    assert forwarded.headers["authorization"] == f"Bearer {TEST_KEY}"

    import json

    sent = json.loads(forwarded.content)
    assert sent["model"] == MODEL
    assert sent["messages"] == [{"role": "user", "content": "Hello"}]
    assert sent["max_completion_tokens"] == 8
    assert sent["temperature"] == 0.2
    assert sent["stream"] is False

    # Served model is preserved, never replaced by the requested one.
    assert result.model == "tb-served-model-x"
    assert result.id == "chatcmpl-abc"
    assert result.created == 1_700_000_123
    assert result.provider == "top_billing"
    assert result.upstream_request_id == "tb_req_adapter_1"
    assert result.finish_reason == "stop"
    assert result.metadata["x-ratelimit-remaining-requests"] == "8"
    assert result.usage is not None
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.total_tokens) == (10, 4, 14)


@pytest.mark.parametrize(
    ("status_code", "expected_error", "expected_code"),
    [
        (400, ProviderInvalidRequest, "upstream_invalid_request"),
        (401, ProviderAuthenticationError, "upstream_authentication_error"),
        (402, ProviderUnavailableError, "upstream_insufficient_credit"),
        (403, ProviderAuthenticationError, "upstream_permission_error"),
        (404, ProviderModelNotFound, "model_not_found"),
        (429, ProviderRateLimitError, "upstream_rate_limit"),
        (500, ProviderUnavailableError, "upstream_server_error"),
    ],
)
async def test_error_mapping(
    status_code: int,
    expected_error: type[Exception],
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"x-request-id": "tb_req_err"}
        if status_code == 429:
            headers["retry-after"] = "5"
        return httpx.Response(status_code, json={"error": {}}, headers=headers)

    provider, client = make_provider(handler)
    try:
        with pytest.raises(expected_error) as exc_info:
            await provider.generate(provider_request())
    finally:
        await client.aclose()

    assert exc_info.value.code == expected_code  # type: ignore[attr-defined]
    assert exc_info.value.upstream_request_id == "tb_req_err"  # type: ignore[attr-defined]
    if status_code == 429:
        assert exc_info.value.retry_after == "5"  # type: ignore[attr-defined]


async def test_timeout_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider, client = make_provider(handler)
    try:
        with pytest.raises(ProviderTimeoutError):
            await provider.generate(provider_request())
    finally:
        await client.aclose()


async def test_connection_error_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider, client = make_provider(handler)
    try:
        with pytest.raises(ProviderUnavailableError):
            await provider.generate(provider_request())
    finally:
        await client.aclose()


async def test_secret_redaction() -> None:
    sentinel = "tb_sentinel_provider_secret"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = TopBillingClient(
        api_key=sentinel,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )
    provider = TopBillingProvider(client)
    try:
        with pytest.raises(ProviderTimeoutError) as exc_info:
            await provider.generate(provider_request())
    finally:
        await client.aclose()

    assert sentinel not in str(exc_info.value)
    assert sentinel not in repr(exc_info.value)
    assert sentinel not in repr(client)


async def test_streaming_is_rejected() -> None:
    provider, client = make_provider(lambda request: completion_response())
    try:
        with pytest.raises(ProviderInvalidRequest):
            await provider.generate(provider_request(stream=True))
    finally:
        await client.aclose()


async def test_not_configured_when_api_key_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "tb_api_key", SecretStr(""))
    provider, client = make_provider(lambda request: completion_response())

    try:
        assert provider.is_configured() is False
    finally:
        await client.aclose()
