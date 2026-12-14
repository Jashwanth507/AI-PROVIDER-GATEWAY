"""Mocked tests for the Top Billing client. No live requests are made."""

import httpx
import pytest

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import (
    TopBillingAuthenticationError,
    TopBillingInvalidResponseError,
    TopBillingNotConfiguredError,
    TopBillingPermissionError,
    TopBillingRateLimitError,
    TopBillingServerError,
    TopBillingTimeoutError,
)

pytestmark = pytest.mark.anyio

TEST_KEY = "tb_test_key_not_a_real_secret"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


def make_client(handler, api_key: str = TEST_KEY) -> TopBillingClient:
    return TopBillingClient(
        api_key=api_key,
        base_url="https://api.topbilling.in/v1",
        transport=httpx.MockTransport(handler),
    )


def model_list_response(*, has_more: bool = False) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": [
                {
                    "id": "model-a",
                    "object": "model",
                    "owned_by": "topbilling",
                    "display_name": "Model A",
                    "context_window": 128000,
                    "max_output_tokens": 8192,
                    "capabilities": ["chat", "streaming"],
                }
            ],
            "has_more": has_more,
        },
        headers={"x-request-id": "req-abc_123"},
    )


async def test_list_models_success() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return model_list_response(has_more=True)

    async with make_client(handler) as client:
        result = await client.list_models(limit=25)

    request = captured["request"]
    assert request.method == "GET"
    assert request.url.scheme == "https"
    assert request.url.host == "api.topbilling.in"
    assert request.url.path == "/v1/models"
    assert request.url.params["limit"] == "25"

    assert result.status_code == 200
    assert result.request_id == "req-abc_123"
    assert result.has_more is True
    assert [model.id for model in result.models] == ["model-a"]
    assert result.models[0].display_name == "Model A"
    assert result.models[0].capabilities == ("chat", "streaming")
    assert result.models[0].context_window == 128000


async def test_authorization_header_is_bearer() -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return model_list_response()

    async with make_client(handler) as client:
        await client.list_models()

    request = captured["request"]
    assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
    assert "x-api-key" not in request.headers


async def test_missing_api_key_does_not_send_request() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return model_list_response()

    async with make_client(handler, api_key="") as client:
        with pytest.raises(TopBillingNotConfiguredError):
            await client.list_models()

    assert called is False


@pytest.mark.parametrize(
    ("status_code", "headers", "expected_error"),
    [
        (401, {}, TopBillingAuthenticationError),
        (403, {}, TopBillingPermissionError),
        (429, {"retry-after": "9"}, TopBillingRateLimitError),
        (500, {}, TopBillingServerError),
    ],
)
async def test_http_error_responses(
    status_code: int,
    headers: dict[str, str],
    expected_error: type[Exception],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            json={"error": {"message": "provider detail"}},
            headers={"x-request-id": "req-error", **headers},
        )

    async with make_client(handler) as client:
        with pytest.raises(expected_error) as exc_info:
            await client.list_models()

    assert exc_info.value.status_code == status_code  # type: ignore[attr-defined]
    assert exc_info.value.request_id == "req-error"  # type: ignore[attr-defined]
    if status_code == 429:
        assert exc_info.value.retry_after == "9"  # type: ignore[attr-defined]


async def test_timeout_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    async with make_client(handler) as client:
        with pytest.raises(TopBillingTimeoutError):
            await client.list_models()


async def test_invalid_json_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"<html>not json</html>", headers={"content-type": "text/html"}
        )

    async with make_client(handler) as client:
        with pytest.raises(TopBillingInvalidResponseError):
            await client.list_models()


async def test_unexpected_payload_shape_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"display_name": "missing id"}]})

    async with make_client(handler) as client:
        with pytest.raises(TopBillingInvalidResponseError):
            await client.list_models()


async def test_invalid_limit_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return model_list_response()

    async with make_client(handler) as client:
        with pytest.raises(ValueError):
            await client.list_models(limit=0)
        with pytest.raises(ValueError):
            await client.list_models(limit=1001)


async def test_request_id_is_sanitized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": []},
            headers={"x-request-id": "req 123<script>"},
        )

    async with make_client(handler) as client:
        result = await client.list_models()

    assert result.request_id == "req123script"


async def test_secret_is_redacted_from_errors_and_repr() -> None:
    sentinel = "tb_sentinel_secret_value"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = make_client(handler, api_key=sentinel)
    try:
        with pytest.raises(TopBillingTimeoutError) as exc_info:
            await client.list_models()
    finally:
        await client.aclose()

    assert sentinel not in str(exc_info.value)
    assert sentinel not in repr(exc_info.value)
    assert sentinel not in repr(client)
