"""Gemini adapter (official Generative Language REST API).

Only used when GEMINI_API_KEY is configured. This project has no Gemini model
mapped in the routing layer yet, so the adapter is dormant by default. It
supports text content only and does not implement streaming.
"""

import uuid
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import settings
from app.providers.base import (
    BaseProvider,
    ProviderChoice,
    ProviderKind,
    ProviderMessage,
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


class GeminiPart(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str | None = None


class GeminiContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str | None = None
    parts: list[GeminiPart] = Field(default_factory=list)


class GeminiCandidate(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    content: GeminiContent | None = None
    finish_reason: str | None = Field(default=None, alias="finishReason")


class GeminiUsageMetadata(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    prompt_token_count: int | None = Field(default=None, alias="promptTokenCount")
    candidates_token_count: int | None = Field(
        default=None, alias="candidatesTokenCount"
    )
    total_token_count: int | None = Field(default=None, alias="totalTokenCount")
    cached_content_token_count: int | None = Field(
        default=None, alias="cachedContentTokenCount"
    )


class GeminiResponse(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    candidates: list[GeminiCandidate] = Field(default_factory=list)
    usage_metadata: GeminiUsageMetadata | None = Field(
        default=None, alias="usageMetadata"
    )
    model_version: str | None = Field(default=None, alias="modelVersion")
    response_id: str | None = Field(default=None, alias="responseId")


class GeminiModelInfo(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    name: str
    display_name: str | None = Field(default=None, alias="displayName")
    description: str | None = None
    input_token_limit: int | None = Field(default=None, alias="inputTokenLimit")
    output_token_limit: int | None = Field(
        default=None, alias="outputTokenLimit"
    )
    supported_generation_methods: list[str] = Field(
        default_factory=list, alias="supportedGenerationMethods"
    )


class GeminiModelList(BaseModel):
    model_config = ConfigDict(extra="allow")

    models: list[GeminiModelInfo] = Field(default_factory=list)


def _message_text(message: ProviderMessage) -> str:
    if isinstance(message.content, str):
        return message.content

    texts: list[str] = []
    for part in message.content:
        if part.text is None:
            raise ProviderInvalidRequest(
                "Gemini adapter supports text content only",
                provider=GeminiProvider.provider_name,
            )
        texts.append(part.text)
    return "".join(texts)


def _build_payload(request: ProviderRequest) -> dict:
    contents: list[dict] = []
    system_texts: list[str] = []

    for message in request.messages:
        text = _message_text(message)
        if message.role in {"system", "developer"}:
            system_texts.append(text)
            continue
        contents.append(
            {
                "role": "model" if message.role == "assistant" else "user",
                "parts": [{"text": text}],
            }
        )

    payload: dict = {"contents": contents}
    if system_texts:
        payload["systemInstruction"] = {
            "parts": [{"text": "\n\n".join(system_texts)}]
        }

    generation_config: dict = {}
    if request.temperature is not None:
        generation_config["temperature"] = request.temperature
    if request.max_completion_tokens is not None:
        generation_config["maxOutputTokens"] = request.max_completion_tokens
    if generation_config:
        payload["generationConfig"] = generation_config

    return payload


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return

    retry_after = response.headers.get("retry-after")

    if status in (401, 403):
        raise ProviderAuthenticationError(
            "Gemini rejected the server credential",
            provider=GeminiProvider.provider_name,
        )
    if status == 400:
        message = ""
        try:
            message = str(response.json().get("error", {}).get("message", ""))
        except ValueError:
            pass
        if "api key" in message.lower():
            raise ProviderAuthenticationError(
                "Gemini rejected the server credential",
                provider=GeminiProvider.provider_name,
            )
        raise ProviderInvalidRequest(
            "Gemini rejected the request",
            provider=GeminiProvider.provider_name,
        )
    if status == 404:
        raise ProviderModelNotFound(
            "The requested model is not available at Gemini",
            provider=GeminiProvider.provider_name,
        )
    if status == 429:
        raise ProviderRateLimitError(
            "Gemini rate limit exceeded",
            provider=GeminiProvider.provider_name,
            retry_after=retry_after,
        )
    if 500 <= status <= 599:
        raise ProviderUnavailableError(
            "Gemini returned a server error",
            provider=GeminiProvider.provider_name,
        )
    raise ProviderUnavailableError(
        f"Gemini request failed ({status})",
        provider=GeminiProvider.provider_name,
    )


class GeminiProvider(BaseProvider):
    provider_name = "gemini"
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
            else settings.gemini_api_key.get_secret_value()
        )
        self._base_url = (base_url or settings.gemini_base_url).rstrip("/")
        self._transport = transport
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def list_models(self) -> list[GeminiModelInfo]:
        """GET /v1beta/models using the official key header (never the URL)."""
        if not self._api_key:
            raise ProviderNotConfigured(
                "GEMINI_API_KEY is not configured", provider=self.provider_name
            )

        url = f"{self._base_url}/models"
        headers = {
            "x-goog-api-key": self._api_key,
            "Accept": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                response = await client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Gemini request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach Gemini", provider=self.provider_name
            ) from exc

        _raise_for_status(response)

        try:
            return GeminiModelList.model_validate(response.json()).models
        except (ValueError, ValidationError) as exc:
            raise ProviderResponseError(
                "Gemini returned an invalid model list",
                provider=self.provider_name,
            ) from exc

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.stream:
            raise ProviderInvalidRequest(
                "Streaming is not supported by the Gemini adapter",
                provider=self.provider_name,
            )
        if not self._api_key:
            raise ProviderNotConfigured(
                "GEMINI_API_KEY is not configured",
                provider=self.provider_name,
            )

        url = (
            f"{self._base_url}/models/"
            f"{quote(request.model, safe='')}:generateContent"
        )
        headers = {
            "x-goog-api-key": self._api_key,
            "Accept": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                response = await client.post(
                    url, headers=headers, json=_build_payload(request)
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Gemini request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach Gemini", provider=self.provider_name
            ) from exc

        _raise_for_status(response)

        try:
            parsed = GeminiResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ProviderResponseError(
                "Gemini returned an invalid response",
                provider=self.provider_name,
            ) from exc

        if not parsed.candidates:
            raise ProviderResponseError(
                "Gemini returned no candidates", provider=self.provider_name
            )

        candidate = parsed.candidates[0]
        text = ""
        if candidate.content is not None:
            text = "".join(part.text or "" for part in candidate.content.parts)

        usage_metadata = parsed.usage_metadata
        usage = None
        if usage_metadata is not None:
            input_tokens = usage_metadata.prompt_token_count or 0
            output_tokens = usage_metadata.candidates_token_count or 0
            usage = ProviderUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=usage_metadata.total_token_count
                or input_tokens + output_tokens,
                cached_tokens=usage_metadata.cached_content_token_count,
            )

        return ProviderResponse(
            id=parsed.response_id or f"gemini-{uuid.uuid4().hex}",
            model=parsed.model_version or request.model,
            choices=[
                ProviderChoice(
                    index=0,
                    message=ProviderMessageOut(role="assistant", content=text),
                    finish_reason=candidate.finish_reason,
                )
            ],
            usage=usage,
            provider=self.provider_name,
            upstream_request_id=(
                response.headers.get("x-request-id") or parsed.response_id
            ),
            finish_reason=candidate.finish_reason,
            metadata={
                name: value
                for name in ("x-request-id", "retry-after")
                if (value := response.headers.get(name)) is not None
            },
        )

    async def generate_stream(self, request: ProviderRequest):
        """Incrementally stream Gemini's ``streamGenerateContent`` SSE events."""
        if not self._api_key:
            raise ProviderNotConfigured(
                "GEMINI_API_KEY is not configured",
                provider=self.provider_name,
            )

        url = (
            f"{self._base_url}/models/"
            f"{quote(request.model, safe='')}:streamGenerateContent?alt=sse"
        )
        headers = {
            "x-goog-api-key": self._api_key,
            "Accept": "text/event-stream",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                verify=True,
            ) as client:
                async with client.stream(
                    "POST",
                    url,
                    headers=headers,
                    json=_build_payload(request),
                ) as response:
                    _raise_for_status(response)
                    upstream_request_id = response.headers.get("x-request-id")

                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[len("data:") :].strip()
                        if not data:
                            continue

                        try:
                            chunk = GeminiResponse.model_validate_json(data)
                        except (ValueError, ValidationError) as exc:
                            raise ProviderResponseError(
                                "Gemini returned an invalid stream chunk",
                                provider=self.provider_name,
                                upstream_request_id=upstream_request_id,
                            ) from exc

                        text_parts: list[str] = []
                        finish_reason: str | None = None
                        for candidate in chunk.candidates:
                            finish_reason = (
                                candidate.finish_reason or finish_reason
                            )
                            if candidate.content is not None:
                                text_parts.extend(
                                    part.text or ""
                                    for part in candidate.content.parts
                                )

                        usage = None
                        usage_metadata = chunk.usage_metadata
                        if usage_metadata is not None:
                            input_tokens = usage_metadata.prompt_token_count or 0
                            output_tokens = (
                                usage_metadata.candidates_token_count or 0
                            )
                            usage = ProviderUsage(
                                input_tokens=input_tokens,
                                output_tokens=output_tokens,
                                total_tokens=usage_metadata.total_token_count
                                or input_tokens + output_tokens,
                                cached_tokens=usage_metadata.cached_content_token_count,
                            )

                        content = "".join(text_parts) or None
                        if usage is not None:
                            event_type = StreamEventType.USAGE
                        elif finish_reason:
                            event_type = StreamEventType.FINISH
                        else:
                            event_type = StreamEventType.DELTA

                        yield ProviderStreamEvent(
                            type=event_type,
                            provider=self.provider_name,
                            model=chunk.model_version or request.model,
                            response_id=chunk.response_id,
                            upstream_request_id=upstream_request_id,
                            content=content,
                            finish_reason=finish_reason,
                            usage=usage,
                            # No incompatible Gemini JSON is forwarded raw:
                            # the gateway normalizes these fields instead.
                            raw=None,
                        )

                    yield ProviderStreamEvent(
                        type=StreamEventType.DONE,
                        provider=self.provider_name,
                        model=request.model,
                        upstream_request_id=upstream_request_id,
                    )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "Gemini request timed out", provider=self.provider_name
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                "Could not reach Gemini", provider=self.provider_name
            ) from exc
