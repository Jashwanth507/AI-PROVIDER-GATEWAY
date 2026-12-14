"""Top Billing adapter: wraps the existing TopBillingClient."""

import json
from collections.abc import AsyncIterator

from app.core.config import settings
from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import (
    TopBillingAuthenticationError,
    TopBillingConnectionError,
    TopBillingError,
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
    ChatCompletionRequest as UpstreamChatRequest,
)
from app.integrations.top_billing.schemas import ChatMessage as UpstreamChatMessage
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
    ProviderError,
    ProviderInvalidRequest,
    ProviderModelNotFound,
    ProviderNotConfigured,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _translate_error(exc: TopBillingError) -> ProviderError:
    """Translate Top Billing errors into provider-neutral errors."""
    common = {
        "provider": TopBillingProvider.provider_name,
        "upstream_request_id": exc.request_id,
    }

    if isinstance(exc, TopBillingNotConfiguredError):
        return ProviderNotConfigured(
            "Top Billing is not configured", code="upstream_not_configured", **common
        )
    if isinstance(exc, TopBillingAuthenticationError):
        return ProviderAuthenticationError(
            "Top Billing rejected the server credential",
            code="upstream_authentication_error",
            **common,
        )
    if isinstance(exc, TopBillingPermissionError):
        return ProviderAuthenticationError(
            "Top Billing denied access for this model",
            code="upstream_permission_error",
            **common,
        )
    if isinstance(exc, TopBillingInsufficientCreditError):
        return ProviderUnavailableError(
            "Top Billing has insufficient credits",
            code="upstream_insufficient_credit",
            **common,
        )
    if isinstance(exc, TopBillingModelNotFoundError):
        return ProviderModelNotFound(
            "The requested model is not available at Top Billing",
            code="model_not_found",
            **common,
        )
    if isinstance(exc, TopBillingRateLimitError):
        return ProviderRateLimitError(
            "Top Billing rate limit exceeded",
            retry_after=exc.retry_after,
            code="upstream_rate_limit",
            **common,
        )
    if isinstance(exc, TopBillingTimeoutError):
        return ProviderTimeoutError(
            "Top Billing request timed out", code="upstream_timeout", **common
        )
    if isinstance(exc, TopBillingConnectionError):
        return ProviderUnavailableError(
            "Could not reach Top Billing",
            code="upstream_connection_error",
            **common,
        )
    if isinstance(exc, TopBillingServerError):
        return ProviderUnavailableError(
            "Top Billing returned a server error",
            code="upstream_server_error",
            **common,
        )
    if isinstance(exc, TopBillingInvalidResponseError):
        return ProviderResponseError(
            "Top Billing returned an invalid response",
            code="upstream_invalid_response",
            **common,
        )

    # Remaining TopBillingAPIError (e.g. upstream 400).
    return ProviderInvalidRequest(
        "Top Billing rejected the request",
        code="upstream_invalid_request",
        **common,
    )


def _cached_tokens(details: object) -> int | None:
    """Extract provider-reported cached prompt tokens, if present."""
    if isinstance(details, dict):
        value = details.get("cached_tokens")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


class TopBillingProvider(BaseProvider):
    provider_name = "top_billing"
    provider_kind = ProviderKind.LIVE
    supports_streaming = True

    def __init__(self, client: TopBillingClient) -> None:
        self._client = client

    @property
    def client(self) -> TopBillingClient:
        return self._client

    def is_configured(self) -> bool:
        return bool(settings.tb_api_key.get_secret_value())

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.stream:
            raise ProviderInvalidRequest(
                "Streaming is not supported by the Top Billing adapter",
                provider=self.provider_name,
            )

        upstream_request = UpstreamChatRequest(
            model=request.model,
            messages=[
                UpstreamChatMessage(
                    role=message.role, content=message.upstream_content()
                )
                for message in request.messages
            ],
            max_completion_tokens=request.max_completion_tokens,
            temperature=request.temperature,
            stream=False,
        )

        try:
            result = await self._client.create_chat_completion(
                upstream_request, idempotency_key=request.idempotency_key
            )
        except TopBillingError as exc:
            raise _translate_error(exc) from exc

        usage = result.usage
        return ProviderResponse(
            id=result.id,
            # Never replace the served model with the requested one.
            model=result.model,
            choices=[
                ProviderChoice(
                    index=0,
                    message=ProviderMessageOut(
                        role="assistant", content=result.content
                    ),
                    finish_reason=result.finish_reason,
                )
            ],
            usage=(
                ProviderUsage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    total_tokens=usage.total_tokens,
                    cached_tokens=usage.cached_tokens,
                )
                if usage is not None
                else None
            ),
            provider=self.provider_name,
            upstream_request_id=result.request_id,
            finish_reason=result.finish_reason,
            created=result.created,
            metadata=dict(result.metadata),
        )

    async def generate_stream(
        self, request: ProviderRequest
    ) -> AsyncIterator[ProviderStreamEvent]:
        """Forward real upstream SSE events incrementally."""
        upstream_request = UpstreamChatRequest(
            model=request.model,
            messages=[
                UpstreamChatMessage(
                    role=message.role, content=message.upstream_content()
                )
                for message in request.messages
            ],
            max_completion_tokens=request.max_completion_tokens,
            temperature=request.temperature,
            stream=True,
        )

        try:
            async for item in self._client.stream_chat_completion(
                upstream_request
            ):
                sse = item.sse

                if sse.comment is not None:
                    yield ProviderStreamEvent(
                        type=StreamEventType.KEEPALIVE,
                        provider=self.provider_name,
                        upstream_request_id=item.request_id,
                        comment=sse.comment,
                    )
                    continue

                if sse.data is None:
                    continue

                if sse.data.strip() == "[DONE]":
                    yield ProviderStreamEvent(
                        type=StreamEventType.DONE,
                        provider=self.provider_name,
                        upstream_request_id=item.request_id,
                    )
                    continue

                try:
                    chunk = json.loads(sse.data)
                except ValueError as exc:
                    raise ProviderResponseError(
                        "Top Billing returned an invalid stream chunk",
                        provider=self.provider_name,
                        upstream_request_id=item.request_id,
                    ) from exc
                if not isinstance(chunk, dict):
                    raise ProviderResponseError(
                        "Top Billing returned an invalid stream chunk",
                        provider=self.provider_name,
                        upstream_request_id=item.request_id,
                    )

                content_parts: list[str] = []
                role: str | None = None
                finish_reason: str | None = None
                tool_call_delta: dict | None = None

                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        content_parts.append(delta["content"])
                    role = delta.get("role") or role
                    finish_reason = choice.get("finish_reason") or finish_reason
                    if delta.get("tool_calls"):
                        tool_call_delta = {"tool_calls": delta["tool_calls"]}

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
                        cached_tokens=_cached_tokens(
                            usage_payload.get("prompt_tokens_details")
                        ),
                    )

                content = "".join(content_parts) or None
                if usage is not None:
                    event_type = StreamEventType.USAGE
                elif finish_reason:
                    event_type = StreamEventType.FINISH
                elif tool_call_delta:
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
                    upstream_request_id=item.request_id,
                    content=content,
                    role=role,
                    finish_reason=finish_reason,
                    usage=usage,
                    tool_call_delta=tool_call_delta,
                    raw=chunk,
                )
        except TopBillingError as exc:
            raise _translate_error(exc) from exc
