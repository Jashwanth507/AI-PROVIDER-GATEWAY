"""Asynchronous Top Billing API client.

Credentials come from settings (``TB_API_KEY`` is a SecretStr) and are only
ever placed in the Authorization header. They are never logged, included in
error messages or exposed in ``repr``.
"""

import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.core.sse import parse_sse
from app.integrations.top_billing.errors import (
    TopBillingAPIError,
    TopBillingAuthenticationError,
    TopBillingConnectionError,
    TopBillingInsufficientCreditError,
    TopBillingInvalidResponseError,
    TopBillingModelNotFoundError,
    TopBillingNotConfiguredError,
    TopBillingPermissionError,
    TopBillingRateLimitError,
    TopBillingServerError,
    TopBillingTimeoutError,
)
from app.integrations.top_billing.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatCompletionResult,
    ModelInfo,
    ModelListResult,
    TokenUsage,
    TopBillingModel,
    TopBillingModelList,
    TopBillingStreamEvent,
)

logger = logging.getLogger(__name__)

MAX_MODELS_LIMIT = 1000
_REQUEST_ID_PATTERN = re.compile(r"[^A-Za-z0-9._-]")
_MAX_REQUEST_ID_LENGTH = 64

# Response headers worth keeping for observability (no secrets).
_METADATA_HEADERS = (
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "retry-after",
    "tb-spend-warning",
)


def sanitize_request_id(value: str | None) -> str | None:
    """Keep request ids printable and bounded (they are not secrets)."""
    if not value:
        return None
    cleaned = _REQUEST_ID_PATTERN.sub("", value)[:_MAX_REQUEST_ID_LENGTH]
    return cleaned or None


def _response_metadata(response: httpx.Response) -> dict[str, str]:
    return {
        name: value
        for name in _METADATA_HEADERS
        if (value := response.headers.get(name)) is not None
    }


def _cached_tokens(details: object) -> int | None:
    """Extract provider-reported cached prompt tokens, if present."""
    if isinstance(details, dict):
        value = details.get("cached_tokens")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _pricing(item: TopBillingModel) -> dict[str, Any] | None:
    pricing = (item.model_extra or {}).get("pricing")
    return pricing if isinstance(pricing, dict) else None


class TopBillingClient:
    """Minimal async client for the documented Top Billing endpoints."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: httpx.Timeout | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = (
            api_key
            if api_key is not None
            else settings.tb_api_key.get_secret_value()
        )
        self._base_url = (base_url or settings.tb_base_url).rstrip("/")
        self._timeout = timeout or httpx.Timeout(
            connect=settings.tb_connect_timeout_seconds,
            read=settings.tb_read_timeout_seconds,
            write=settings.tb_read_timeout_seconds,
            pool=settings.tb_connect_timeout_seconds,
        )
        self._client = httpx.AsyncClient(
            timeout=self._timeout,
            transport=transport,
            verify=True,  # TLS certificate verification is never disabled
        )

    def __repr__(self) -> str:
        return f"TopBillingClient(base_url={self._base_url!r})"

    async def __aenter__(self) -> "TopBillingClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _auth_headers(self) -> dict[str, str]:
        if not self._api_key:
            raise TopBillingNotConfiguredError(
                "TB_API_KEY is not configured; set it in backend/.env"
            )
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    async def list_models(self, limit: int | None = None) -> ModelListResult:
        """GET /v1/models, optionally with the documented ``limit`` (max 1000).

        The API documents only ``limit`` for pagination, so ``has_more`` is
        surfaced on the result rather than inventing a cursor parameter.
        """
        if limit is not None and not 1 <= limit <= MAX_MODELS_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_MODELS_LIMIT}")

        response = await self._request(
            "GET", "/models", params={"limit": limit} if limit is not None else None
        )
        request_id = sanitize_request_id(response.headers.get("x-request-id"))
        payload = self._parse_json(response, request_id)

        try:
            page = TopBillingModelList.model_validate(payload)
        except ValidationError as exc:
            raise TopBillingInvalidResponseError(
                "Top Billing response did not match the documented model list schema",
                status_code=response.status_code,
                request_id=request_id,
            ) from exc

        models = tuple(
            ModelInfo(
                id=item.id,
                display_name=item.display_name,
                capabilities=tuple(item.capabilities),
                context_window=item.context_window,
                max_output_tokens=item.max_output_tokens,
                owned_by=item.owned_by,
                pricing=_pricing(item),
            )
            for item in page.data
        )
        return ModelListResult(
            models=models,
            has_more=page.has_more,
            request_id=request_id,
            status_code=response.status_code,
        )

    async def list_all_models(self) -> ModelListResult:
        """Fetch the largest documented page and flag truncation."""
        result = await self.list_models(limit=MAX_MODELS_LIMIT)
        if result.has_more:
            logger.warning(
                "Top Billing reported has_more at the maximum documented limit; "
                "no pagination cursor is documented"
            )
        return result

    async def create_chat_completion(
        self,
        request: ChatCompletionRequest,
        *,
        idempotency_key: str | None = None,
    ) -> ChatCompletionResult:
        """POST /v1/chat/completions.

        Non-streaming requests are validated against the documented response
        schema. Streaming requests are aggregated from SSE into the same
        result type (incremental delivery belongs to the gateway layer).
        ``Idempotency-Key`` is only sent for non-streaming requests, as
        documented.
        """
        if request.stream and idempotency_key:
            raise ValueError(
                "Idempotency-Key is only supported for non-streaming requests"
            )

        payload = request.model_dump(exclude_none=True)
        extra_headers = (
            {"Idempotency-Key": idempotency_key} if idempotency_key else None
        )

        if request.stream:
            payload["stream_options"] = {"include_usage": True}
            return await self._stream_chat_completion(payload)

        response = await self._request(
            "POST",
            "/chat/completions",
            json_body=payload,
            extra_headers=extra_headers,
        )
        request_id = sanitize_request_id(response.headers.get("x-request-id"))
        data = self._parse_json(response, request_id)

        try:
            completion = ChatCompletionResponse.model_validate(data)
        except ValidationError as exc:
            raise TopBillingInvalidResponseError(
                "Top Billing response did not match the documented chat schema",
                status_code=response.status_code,
                request_id=request_id,
            ) from exc

        choice = completion.choices[0]
        usage = completion.usage
        return ChatCompletionResult(
            id=completion.id,
            model=completion.model,
            content=choice.message.content or "",
            finish_reason=choice.finish_reason,
            usage=(
                TokenUsage(
                    input_tokens=usage.prompt_tokens,
                    output_tokens=usage.completion_tokens,
                    total_tokens=usage.total_tokens,
                    cached_tokens=_cached_tokens(usage.prompt_tokens_details),
                )
                if usage is not None
                else None
            ),
            request_id=request_id,
            status_code=response.status_code,
            created=completion.created,
            metadata=_response_metadata(response),
        )

    async def stream_chat_completion(
        self, request: ChatCompletionRequest
    ) -> AsyncIterator[TopBillingStreamEvent]:
        """Yield raw upstream SSE events as they arrive (true incremental).

        ``Idempotency-Key`` is not sent: Top Billing documents it only for
        non-streaming requests. No retry is performed for this POST.
        """
        headers = self._auth_headers()
        payload = request.model_dump(exclude_none=True)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        url = f"{self._base_url}/chat/completions"

        try:
            async with self._client.stream(
                "POST", url, headers=headers, json=payload
            ) as response:
                self._raise_for_status(response)
                request_id = sanitize_request_id(
                    response.headers.get("x-request-id")
                )
                metadata = _response_metadata(response)
                status_code = response.status_code

                async for event in parse_sse(response.aiter_lines()):
                    yield TopBillingStreamEvent(
                        sse=event,
                        request_id=request_id,
                        metadata=metadata,
                        status_code=status_code,
                    )
        except httpx.TimeoutException as exc:
            raise TopBillingTimeoutError(
                "Top Billing request timed out"
            ) from exc
        except httpx.RequestError as exc:
            raise TopBillingConnectionError(
                "Could not connect to Top Billing"
            ) from exc

    async def _stream_chat_completion(
        self, payload: dict[str, object]
    ) -> ChatCompletionResult:
        headers = self._auth_headers()
        url = f"{self._base_url}/chat/completions"

        content_parts: list[str] = []
        usage: TokenUsage | None = None
        finish_reason: str | None = None
        completion_id = ""
        created: int | None = None
        model = str(payload["model"])
        request_id: str | None = None
        status_code = 200
        metadata: dict[str, str] = {}

        try:
            async with self._client.stream(
                "POST", url, headers=headers, json=payload
            ) as response:
                self._raise_for_status(response)
                request_id = sanitize_request_id(
                    response.headers.get("x-request-id")
                )
                status_code = response.status_code
                metadata = _response_metadata(response)

                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError as exc:
                        raise TopBillingInvalidResponseError(
                            "Top Billing returned an invalid stream chunk",
                            status_code=status_code,
                            request_id=request_id,
                        ) from exc
                    if not isinstance(chunk, dict):
                        raise TopBillingInvalidResponseError(
                            "Top Billing returned an invalid stream chunk",
                            status_code=status_code,
                            request_id=request_id,
                        )

                    completion_id = str(chunk.get("id") or completion_id)
                    created = chunk.get("created") or created
                    model = str(chunk.get("model") or model)
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        content = delta.get("content")
                        if content:
                            content_parts.append(content)
                        if choice.get("finish_reason"):
                            finish_reason = choice["finish_reason"]
                    chunk_usage = chunk.get("usage")
                    if chunk_usage:
                        usage = TokenUsage(
                            input_tokens=chunk_usage.get("prompt_tokens", 0),
                            output_tokens=chunk_usage.get("completion_tokens", 0),
                            total_tokens=chunk_usage.get("total_tokens", 0),
                            cached_tokens=_cached_tokens(
                                chunk_usage.get("prompt_tokens_details")
                            ),
                        )
        except httpx.TimeoutException as exc:
            raise TopBillingTimeoutError("Top Billing request timed out") from exc
        except httpx.RequestError as exc:
            raise TopBillingConnectionError(
                "Could not connect to Top Billing"
            ) from exc

        return ChatCompletionResult(
            id=completion_id or "stream",
            model=model,
            content="".join(content_parts),
            finish_reason=finish_reason,
            usage=usage,
            request_id=request_id,
            status_code=status_code,
            created=created,
            metadata=metadata,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, object] | None = None,
        json_body: dict[str, object] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = self._auth_headers()
        if extra_headers:
            headers.update(extra_headers)
        url = f"{self._base_url}{path}"

        try:
            response = await self._client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
            )
        except httpx.TimeoutException as exc:
            raise TopBillingTimeoutError("Top Billing request timed out") from exc
        except httpx.RequestError as exc:
            raise TopBillingConnectionError(
                "Could not connect to Top Billing"
            ) from exc

        self._raise_for_status(response)
        return response

    @staticmethod
    def _parse_json(response: httpx.Response, request_id: str | None) -> object:
        try:
            return response.json()
        except ValueError as exc:
            raise TopBillingInvalidResponseError(
                "Top Billing returned invalid JSON",
                status_code=response.status_code,
                request_id=request_id,
            ) from exc

    async def get_usage(self) -> dict:
        """GET /usage: upstream credit balance, spend and limits."""
        response = await self._request("GET", "/usage")
        payload = self._parse_json(
            response, sanitize_request_id(response.headers.get("x-request-id"))
        )
        if not isinstance(payload, dict):
            raise TopBillingInvalidResponseError(
                "Top Billing returned an invalid usage payload",
                status_code=response.status_code,
            )
        return payload

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        status = response.status_code
        if status < 400:
            return

        request_id = sanitize_request_id(response.headers.get("x-request-id"))

        if status == 401:
            raise TopBillingAuthenticationError(
                "Top Billing rejected the API key (401)",
                status_code=status,
                request_id=request_id,
            )
        if status == 402:
            raise TopBillingInsufficientCreditError(
                "Top Billing balance, spend limit or project cap exhausted (402)",
                status_code=status,
                request_id=request_id,
            )
        if status == 403:
            raise TopBillingPermissionError(
                "Top Billing key lacks permission (403); the required scope must be enabled",
                status_code=status,
                request_id=request_id,
            )
        if status == 404:
            raise TopBillingModelNotFoundError(
                "Top Billing model or resource not found (404)",
                status_code=status,
                request_id=request_id,
            )
        if status == 429:
            raise TopBillingRateLimitError(
                "Top Billing rate limit exceeded (429)",
                retry_after=response.headers.get("retry-after"),
                request_id=request_id,
            )
        if 500 <= status <= 599:
            raise TopBillingServerError(
                f"Top Billing server error ({status})",
                status_code=status,
                request_id=request_id,
            )
        raise TopBillingAPIError(
            f"Top Billing request failed ({status})",
            status_code=status,
            request_id=request_id,
        )
