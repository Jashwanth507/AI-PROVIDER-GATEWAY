"""Common provider interface and normalized request/response models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_MESSAGE_CHARS = 100_000


class ProviderKind(StrEnum):
    LIVE = "live"
    MOCK = "mock"


class ChatContentPart(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str = Field(min_length=1, max_length=32)
    text: str | None = None
    image_url: dict[str, Any] | None = None


class ProviderMessage(BaseModel):
    """One normalized chat message shared by the API and provider layers."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: str | list[ChatContentPart]

    @field_validator("content")
    @classmethod
    def validate_content(
        cls, value: str | list[ChatContentPart]
    ) -> str | list[ChatContentPart]:
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("message content must not be empty")
            if len(value) > MAX_MESSAGE_CHARS:
                raise ValueError(
                    f"message content must be at most {MAX_MESSAGE_CHARS} characters"
                )
            return value

        if not value:
            raise ValueError("message content parts must not be empty")
        for part in value:
            if part.type == "text" and not (part.text or "").strip():
                raise ValueError("text parts must contain non-empty text")
        return value

    def upstream_content(self) -> str | list[dict[str, Any]]:
        if isinstance(self.content, str):
            return self.content
        return [part.model_dump(exclude_none=True) for part in self.content]


class ProviderRequest(BaseModel):
    """Normalized request passed to every adapter."""

    model: str = Field(min_length=1)
    messages: list[ProviderMessage] = Field(min_length=1)
    temperature: float | None = None
    max_completion_tokens: int | None = None
    stream: bool = False
    idempotency_key: str | None = None


class ProviderUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    # Provider-reported cached prompt tokens when the adapter exposes them;
    # None means "not reported", never zero. Not persisted (no column) and
    # never billed separately from input tokens.
    cached_tokens: int | None = Field(default=None, ge=0)


class ProviderMessageOut(BaseModel):
    role: str
    content: str


class ProviderChoice(BaseModel):
    index: int = 0
    message: ProviderMessageOut
    finish_reason: str | None = None


class ProviderResponse(BaseModel):
    """Normalized response returned by every adapter.

    ``model`` is the model the provider actually reports serving; adapters must
    never replace it with the requested model.
    """

    id: str
    model: str
    choices: list[ProviderChoice] = Field(min_length=1)
    usage: ProviderUsage | None = None
    provider: str
    upstream_request_id: str | None = None
    finish_reason: str | None = None
    created: int | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class StreamEventType(StrEnum):
    START = "start"
    DELTA = "delta"
    TOOL_CALL_DELTA = "tool_call_delta"
    USAGE = "usage"
    FINISH = "finish"
    DONE = "done"
    KEEPALIVE = "keepalive"
    ERROR = "error"


class ProviderStreamEvent(BaseModel):
    """One normalized streaming event.

    ``raw`` keeps the provider's original event object so the gateway can
    forward it without fabricating ids, models, token counts or finish reasons.
    """

    type: StreamEventType
    provider: str | None = None
    model: str | None = None
    response_id: str | None = None
    created: int | None = None
    upstream_request_id: str | None = None
    content: str | None = None
    role: str | None = None
    finish_reason: str | None = None
    usage: ProviderUsage | None = None
    tool_call_delta: dict[str, Any] | None = None
    raw: dict[str, Any] | None = None
    comment: str | None = None


class BaseProvider(ABC):
    """Interface every provider adapter implements."""

    provider_name: str
    provider_kind: ProviderKind
    supports_streaming: bool = False

    def is_configured(self) -> bool:
        """Whether this adapter has everything it needs to run."""
        return True

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Run one non-streaming (or aggregated) generation."""
        raise NotImplementedError

    async def generate_stream(
        self, request: ProviderRequest
    ) -> AsyncIterator[ProviderStreamEvent]:
        """Yield incremental events. Adapters must opt in explicitly."""
        raise NotImplementedError(
            f"Streaming is not supported by provider {self.provider_name}"
        )
        yield  # pragma: no cover - makes this an async generator
