"""Deterministic mock providers for development and tests.

Mock providers are always identified as MOCK in their response ``provider``
field and are disabled when ``APP_ENV=production``.
"""

import hashlib

from app.core.config import settings
from app.providers.base import (
    BaseProvider,
    ProviderChoice,
    ProviderKind,
    ProviderMessageOut,
    ProviderRequest,
    ProviderResponse,
)
from app.providers.errors import ProviderNotConfigured, ProviderInvalidRequest


class MockProvider(BaseProvider):
    """Deterministic in-process provider. Never performs network calls."""

    provider_name = "mock"
    provider_kind = ProviderKind.MOCK
    supports_streaming = False
    mock_label = "mock"

    def is_configured(self) -> bool:
        return settings.app_env.strip().lower() != "production"

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        if not self.is_configured():
            raise ProviderNotConfigured(
                "Mock providers are disabled in production",
                provider=self.provider_name,
            )

        last_user = next(
            (m for m in reversed(request.messages) if m.role == "user"),
            request.messages[-1],
        )
        if isinstance(last_user.content, str):
            prompt = last_user.content
        else:
            prompt = " ".join(part.text or "" for part in last_user.content)

        digest = hashlib.sha256(
            f"{request.model}:{prompt}".encode("utf-8")
        ).hexdigest()[:16]

        return ProviderResponse(
            id=f"mock-{self.provider_name}-{digest}",
            model=request.model,
            choices=[
                ProviderChoice(
                    index=0,
                    message=ProviderMessageOut(
                        role="assistant",
                        content=f"[MOCK {self.provider_name}] {prompt[:200]}",
                    ),
                    finish_reason="stop",
                )
            ],
            usage=None,
            provider=self.mock_label,
            finish_reason="stop",
            metadata={"mock": "true"},
        )

    async def generate_stream(self, request: ProviderRequest):
        raise ProviderInvalidRequest(
            "Mock providers do not support streaming",
            provider=self.provider_name,
        )
        yield  # pragma: no cover - makes this an async generator
