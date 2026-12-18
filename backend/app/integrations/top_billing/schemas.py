"""Top Billing model-listing wire schemas and domain results."""

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.sse import SSEEvent


class TopBillingModel(BaseModel):
    """One entry of GET /v1/models (per the official documentation)."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    object: str | None = None
    owned_by: str | None = None
    display_name: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    capabilities: list[str] = Field(default_factory=list)


class TopBillingModelList(BaseModel):
    """GET /v1/models response envelope."""

    model_config = ConfigDict(extra="allow")

    object: str | None = None
    data: list[TopBillingModel]
    has_more: bool = False


@dataclass(frozen=True)
class ModelInfo:
    """Normalized model metadata used by the gateway."""

    id: str
    display_name: str | None
    capabilities: tuple[str, ...]
    context_window: int | None
    max_output_tokens: int | None
    owned_by: str | None
    # Top Billing's own per-1M-token cost, when the listing includes it
    # (e.g. {"input_per_million": 12.5, "output_per_million": 50}).
    pricing: dict[str, Any] | None = None


@dataclass(frozen=True)
class ModelListResult:
    """Result of a model listing call, including transport metadata."""

    models: tuple[ModelInfo, ...]
    has_more: bool
    request_id: str | None
    status_code: int


class ChatMessage(BaseModel):
    """One OpenAI-compatible chat message."""

    model_config = ConfigDict(extra="allow")

    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]]


class ChatCompletionRequest(BaseModel):
    """Supported subset of the documented chat completions request."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False


class ChatCompletionMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str
    content: str | None = None


class ChatCompletionChoice(BaseModel):
    model_config = ConfigDict(extra="allow")

    index: int = 0
    message: ChatCompletionMessage
    finish_reason: str | None = None


class ChatUsage(BaseModel):
    """Token usage reported by the provider (never estimated)."""

    model_config = ConfigDict(extra="allow")

    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    prompt_tokens_details: dict[str, Any] | None = None


class ChatCompletionResponse(BaseModel):
    """POST /v1/chat/completions response envelope."""

    model_config = ConfigDict(extra="allow")

    id: str
    object: str | None = None
    created: int | None = None
    model: str
    choices: list[ChatCompletionChoice] = Field(min_length=1)
    usage: ChatUsage | None = None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_tokens: int | None = None


@dataclass(frozen=True)
class ChatCompletionResult:
    """Normalized chat result plus transport metadata."""

    id: str
    model: str
    content: str
    finish_reason: str | None
    usage: TokenUsage | None
    request_id: str | None
    status_code: int
    created: int | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TopBillingStreamEvent:
    """One raw SSE event from the upstream stream, with correlation metadata."""

    sse: SSEEvent
    request_id: str | None
    metadata: dict[str, str]
    status_code: int
