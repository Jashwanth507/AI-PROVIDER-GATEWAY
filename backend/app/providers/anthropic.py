"""Real Anthropic adapter: Messages API, non-streaming and streaming."""

import json
from collections.abc import AsyncIterator

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import settings
from app.core.sse import parse_sse
from app.providers.base import (
    BaseProvider,
    ProviderChoice,
    ProviderKind,
    ProviderMessageOut,
    ProviderRequest,
    ProviderResponse,
    ProviderStreamEvent,
    ProviderUsage,
    StreamEventType,
)
from app.providers.errors import (
    ProviderAuthenticationError,
    ProviderInvalidRequest,
    ProviderModelNotFound,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_TOKENS = 1024


class AnthropicUsage(BaseModel):
    model_config = ConfigDict(extra="allow")

    input_tokens: int = 0
    output_tokens: int = 0


class AnthropicContentBlock(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str
    text: str | None = None


class AnthropicResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    model: str
    content: list[AnthropicContentBlock] = Field(default_factory=list)
    stop_reason: str | None = None
    usage: AnthropicUsage | None = None


def _request_id(response: httpx.Response) -> str | None:
    return response.headers.get("request-id") or response.headers.get("x-request-id")


def _raise_for_status(response: httpx.Response, provider: str) -> None:
    status = response.status_code
    if status < 400:
        return
    request_id = _request_id(response)

    if status in (401, 403):
        raise ProviderAuthenticationError(
            "Anthropic rejected the server credential",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 400:
        raise ProviderInvalidRequest(
            "Anthropic rejected the request",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 404:
        raise ProviderModelNotFound(
            "The requested model is not available at Anthropic",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 429:
        raise ProviderRateLimitError(
            "Anthropic rate limit exceeded",
            provider=provider,
            upstream_request_id=request_id,
            retry_after=response.headers.get("retry-after"),
        )
    if 500 <= status <= 599:
        raise ProviderUnavailableError(
            "Anthropic returned a server error",
            provider=provider,
            upstream_request_id=request_id,
        )
    raise ProviderUnavailableError(
        f"Anthropic request failed ({status})",
        provider=provider,
        upstream_request_id=request_id,
    )


def _text_of(message) -> str:
    if isinstance(message.content, str):
        return message.content
    texts = []
    for part in message.content:
        if part.text is None:
            raise ProviderInvalidRequest(
                "Anthropic adapter supports text content only",
                provider=AnthropicProvider.provider_name,
            )
        texts.append(part.text)
    return "".join(texts)


class AnthropicProvider(BaseProvider):
    provider_name = "anthropic"
    provider_kind = ProviderKind.LIVE
    supports_streaming = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        api_version: str | None = None,
    ) -> None:
        self._api_key = (
            api_key
            if api_key is not None
            else settings.anthropic_api_key.get_secret_value()
        )
        self._base_url = (base_url or settings.anthropic_base_url).rstrip("/")
        self._transport = transport
        self._timeout = timeout_seconds
        self._api_version = api_version or settings.anthropic_version

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ProviderNotConfigured(
                "ANTHROPIC_API_KEY is not configured", provider=self.provider_name
            )
        return {
            "x-api-key": self._api_key,
            "anthropic-version": self._api_version,
            "Accept": "application/json",
        }

    @staticmethod
    def _payload(request: ProviderRequest, *, stream: bool) -> dict:
        system_parts: list[str] = []
        messages: list[dict] = []
        for message in request.messages:
            text = _text_of(message)
            if message.role in {"system", "developer"}:
                system_parts.append(text)
            else:
                messages.append(
                    {
                        "role": "assistant"
                        if message.role == "assistant"
                        else "user",
                        "content": text,
                    }
                )

        payload: dict = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_completion_tokens or DEFAULT_MAX_TOKENS,
            "stream": stream,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        return payload

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        headers = self._headers()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                response = await client.post(
                    f"{self._base_url}/messages",
                    headers=headers,
                    json=self._payload(request, stream=False),
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Anthropic request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach Anthropic", provider=self.provider_name
            ) from exc

        _raise_for_status(response, self.provider_name)

        try:
            data = AnthropicResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ProviderResponseError(
                "Anthropic returned an invalid response",
                provider=self.provider_name,
            ) from exc

        content = "".join(block.text or "" for block in data.content)
        usage = data.usage
        return ProviderResponse(
            id=data.id,
            model=data.model,
            choices=[
                ProviderChoice(
                    index=0,
                    message=ProviderMessageOut(role="assistant", content=content),
                    finish_reason=data.stop_reason,
                )
            ],
            usage=(
                ProviderUsage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.input_tokens + usage.output_tokens,
                )
                if usage is not None
                else None
            ),
            provider=self.provider_name,
            upstream_request_id=_request_id(response),
            finish_reason=data.stop_reason,
        )

    async def generate_stream(
        self, request: ProviderRequest
    ) -> AsyncIterator[ProviderStreamEvent]:
        headers = self._headers()
        response_id: str | None = None
        model = request.model
        input_tokens = 0
        output_tokens = 0

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/messages",
                    headers=headers,
                    json=self._payload(request, stream=True),
                ) as response:
                    _raise_for_status(response, self.provider_name)
                    upstream_request_id = _request_id(response)

                    async for event in parse_sse(response.aiter_lines()):
                        if event.comment is not None:
                            yield ProviderStreamEvent(
                                type=StreamEventType.KEEPALIVE,
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                                comment=event.comment,
                            )
                            continue
                        if event.data is None:
                            continue
                        try:
                            data = json.loads(event.data)
                        except ValueError as exc:
                            raise ProviderResponseError(
                                "Anthropic returned an invalid stream event",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            ) from exc
                        if not isinstance(data, dict):
                            raise ProviderResponseError(
                                "Anthropic returned an invalid stream event",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            )

                        event_type = data.get("type")

                        if event_type == "message_start":
                            message = data.get("message") or {}
                            response_id = message.get("id") or response_id
                            model = message.get("model") or model
                            usage = message.get("usage") or {}
                            input_tokens = int(usage.get("input_tokens") or 0)
                            yield ProviderStreamEvent(
                                type=StreamEventType.START,
                                provider=self.provider_name,
                                model=model,
                                response_id=response_id,
                                upstream_request_id=upstream_request_id,
                            )
                        elif event_type == "content_block_delta":
                            delta = data.get("delta") or {}
                            text = delta.get("text")
                            if text:
                                yield ProviderStreamEvent(
                                    type=StreamEventType.DELTA,
                                    provider=self.provider_name,
                                    model=model,
                                    response_id=response_id,
                                    upstream_request_id=upstream_request_id,
                                    content=text,
                                )
                        elif event_type == "message_delta":
                            delta = data.get("delta") or {}
                            usage = data.get("usage") or {}
                            output_tokens = int(
                                usage.get("output_tokens") or output_tokens
                            )
                            finish_reason = delta.get("stop_reason")
                            yield ProviderStreamEvent(
                                type=StreamEventType.FINISH,
                                provider=self.provider_name,
                                model=model,
                                response_id=response_id,
                                upstream_request_id=upstream_request_id,
                                finish_reason=finish_reason,
                                usage=ProviderUsage(
                                    input_tokens=input_tokens,
                                    output_tokens=output_tokens,
                                    total_tokens=input_tokens + output_tokens,
                                ),
                            )
                        elif event_type == "message_stop":
                            yield ProviderStreamEvent(
                                type=StreamEventType.DONE,
                                provider=self.provider_name,
                                model=model,
                                response_id=response_id,
                                upstream_request_id=upstream_request_id,
                            )
                        elif event_type == "ping":
                            yield ProviderStreamEvent(
                                type=StreamEventType.KEEPALIVE,
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                                comment="ping",
                            )
                        elif event_type == "error":
                            raise ProviderUnavailableError(
                                "Anthropic reported a stream error",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Anthropic request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach Anthropic", provider=self.provider_name
            ) from exc
