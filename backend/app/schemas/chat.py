"""Public OpenAI-compatible chat schemas for the unified gateway API."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from app.providers.base import ChatContentPart, ProviderMessage

MAX_MESSAGES = 100
MAX_TOTAL_CONTENT_CHARS = 200_000
MAX_COMPLETION_TOKENS = 32_768
MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:/-]+$")

# Backwards-compatible name used by earlier API-layer code.
ChatMessageInput = ProviderMessage


class ChatCompletionAPIRequest(BaseModel):
    """Supported subset of the OpenAI chat completions request."""

    model_config = {"extra": "forbid"}

    model: str = Field(min_length=1, max_length=128)
    messages: list[ProviderMessage] = Field(
        min_length=1, max_length=MAX_MESSAGES
    )
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_completion_tokens: int | None = Field(
        default=None, ge=1, le=MAX_COMPLETION_TOKENS
    )
    # Accepted only so the gateway can reject them explicitly with
    # capability_not_supported (tool calling is not implemented
    # end-to-end) instead of silently ignoring them.
    tools: list | None = None
    tool_choice: object | None = None
    stream: bool = False

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        model = value.strip()
        if not MODEL_ID_PATTERN.fullmatch(model):
            raise ValueError("model must be a valid model identifier")
        return model

    @model_validator(mode="after")
    def validate_total_content(self) -> "ChatCompletionAPIRequest":
        total = 0
        for message in self.messages:
            if isinstance(message.content, str):
                total += len(message.content)
            else:
                total += sum(len(part.text or "") for part in message.content)
        if total > MAX_TOTAL_CONTENT_CHARS:
            raise ValueError(
                f"total message content must be at most {MAX_TOTAL_CONTENT_CHARS} characters"
            )
        return self


class ChatChoiceMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str


class ChatChoice(BaseModel):
    index: int = 0
    message: ChatChoiceMessage
    finish_reason: str | None = None


class ChatUsageOut(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class ChatCompletionAPIResponse(BaseModel):
    """OpenAI-compatible response returned by the gateway."""

    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    choices: list[ChatChoice]
    usage: ChatUsageOut | None = None


__all__ = [
    "ChatChoice",
    "ChatChoiceMessage",
    "ChatCompletionAPIRequest",
    "ChatCompletionAPIResponse",
    "ChatContentPart",
    "ChatMessageInput",
    "ChatUsageOut",
]
