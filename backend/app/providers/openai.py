"""Real OpenAI adapter: chat completions, non-streaming and streaming."""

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

RATE_LIMIT_HEADERS = (
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "retry-after",
)


class OpenAIMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str
    content: str | list[dict] | None = None


class OpenAIChoice(BaseModel):
    model_config = ConfigDict(extra="allow")

    index: int = 0
    message: OpenAIMessage
    finish_reason: str | None = None


class OpenAIUsage(BaseModel):
    model_config = ConfigDict(extra="allow")

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class OpenAIResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    created: int | None = None
    model: str
    choices: list[OpenAIChoice] = Field(min_length=1)
    usage: OpenAIUsage | None = None


def _metadata(response: httpx.Response) -> dict[str, str]:
    return {
        name: value
        for name in RATE_LIMIT_HEADERS
        if (value := response.headers.get(name)) is not None
    }


def _raise_for_status(response: httpx.Response, provider: str) -> None:
    status = response.status_code
    if status < 400:
        return
    request_id = response.headers.get("x-request-id")

    if status in (401, 403):
        raise ProviderAuthenticationError(
            "OpenAI rejected the server credential",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 400:
        raise ProviderInvalidRequest(
            "OpenAI rejected the request",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 404:
        raise ProviderModelNotFound(
            "The requested model is not available at OpenAI",
            provider=provider,
            upstream_request_id=request_id,
        )
    if status == 429:
        raise ProviderRateLimitError(
            "OpenAI rate limit exceeded",
            provider=provider,
            upstream_request_id=request_id,
            retry_after=response.headers.get("retry-after"),
        )
    if 500 <= status <= 599:
        raise ProviderUnavailableError(
            "OpenAI returned a server error",
            provider=provider,
            upstream_request_id=request_id,
        )
    raise ProviderUnavailableError(
        f"OpenAI request failed ({status})",
        provider=provider,
        upstream_request_id=request_id,
    )


class OpenAIProvider(BaseProvider):
    provider_name = "openai"
    provider_kind = ProviderKind.LIVE
    supports_streaming = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = (
            api_key
            if api_key is not None
            else settings.openai_api_key.get_secret_value()
        )
        self._base_url = (base_url or settings.openai_base_url).rstrip("/")
        self._transport = transport
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ProviderNotConfigured(
                "OPENAI_API_KEY is not configured", provider=self.provider_name
            )
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }

    @staticmethod
    def _payload(request: ProviderRequest, *, stream: bool) -> dict:
        payload: dict = {
            "model": request.model,
            "messages": [
                {"role": message.role, "content": message.upstream_content()}
                for message in request.messages
            ],
            "stream": stream,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_completion_tokens is not None:
            payload["max_completion_tokens"] = request.max_completion_tokens
        if stream:
            payload["stream_options"] = {"include_usage": True}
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
                    f"{self._base_url}/chat/completions",
                    headers=headers,
                    json=self._payload(request, stream=False),
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "OpenAI request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach OpenAI", provider=self.provider_name
            ) from exc

        _raise_for_status(response, self.provider_name)

        try:
            data = OpenAIResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ProviderResponseError(
                "OpenAI returned an invalid response",
                provider=self.provider_name,
            ) from exc

        choice = data.choices[0]
        content = (
            choice.message.content
            if isinstance(choice.message.content, str)
            else ""
        )
        usage = data.usage
        return ProviderResponse(
            id=data.id,
            model=data.model,
            choices=[
                ProviderChoice(
                    index=choice.index,
                    message=ProviderMessageOut(
                        role=choice.message.role, content=content
                    ),
                    finish_reason=choice.finish_reason,
                )
            ],
            usage=(
                ProviderUsage(
                    input_tokens=usage.prompt_tokens,
                    output_tokens=usage.completion_tokens,
                    total_tokens=usage.total_tokens,
                )
                if usage is not None
                else None
            ),
            provider=self.provider_name,
            upstream_request_id=response.headers.get("x-request-id"),
            finish_reason=choice.finish_reason,
            created=data.created,
            metadata=_metadata(response),
        )

    async def generate_stream(
        self, request: ProviderRequest
    ) -> AsyncIterator[ProviderStreamEvent]:
        headers = self._headers()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=headers,
                    json=self._payload(request, stream=True),
                ) as response:
                    _raise_for_status(response, self.provider_name)
                    upstream_request_id = response.headers.get("x-request-id")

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
                        if event.data.strip() == "[DONE]":
                            yield ProviderStreamEvent(
                                type=StreamEventType.DONE,
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            )
                            continue

                        try:
                            chunk = json.loads(event.data)
                        except ValueError as exc:
                            raise ProviderResponseError(
                                "OpenAI returned an invalid stream chunk",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            ) from exc
                        if not isinstance(chunk, dict):
                            raise ProviderResponseError(
                                "OpenAI returned an invalid stream chunk",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            )

                        contents: list[str] = []
                        role = None
                        finish_reason = None
                        tool_delta = None
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if delta.get("content"):
                                contents.append(delta["content"])
                            role = delta.get("role") or role
                            finish_reason = (
                                choice.get("finish_reason") or finish_reason
                            )
                            if delta.get("tool_calls"):
                                tool_delta = {"tool_calls": delta["tool_calls"]}

                        usage_payload = chunk.get("usage")
                        usage = None
                        if usage_payload:
                            input_tokens = int(usage_payload.get("prompt_tokens") or 0)
                            output_tokens = int(
                                usage_payload.get("completion_tokens") or 0
                            )
                            usage = ProviderUsage(
                                input_tokens=input_tokens,
                                output_tokens=output_tokens,
                                total_tokens=int(
                                    usage_payload.get("total_tokens")
                                    or input_tokens + output_tokens
                                ),
                            )

                        content = "".join(contents) or None
                        if usage is not None:
                            event_type = StreamEventType.USAGE
                        elif finish_reason:
                            event_type = StreamEventType.FINISH
                        elif tool_delta:
                            event_type = StreamEventType.TOOL_CALL_DELTA
                        elif role and content is None:
                            event_type = StreamEventType.START
                        else:
                            event_type = StreamEventType.DELTA

                        yield ProviderStreamEvent(
                            type=event_type,
                            provider=self.provider_name,
                            model=chunk.get("model"),
                            response_id=chunk.get("id"),
                            created=chunk.get("created"),
                            upstream_request_id=upstream_request_id,
                            content=content,
                            role=role,
                            finish_reason=finish_reason,
                            usage=usage,
                            tool_call_delta=tool_delta,
                            # OpenAI chunks are already the public format.
                            raw=chunk,
                        )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "OpenAI request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach OpenAI", provider=self.provider_name
            ) from exc
