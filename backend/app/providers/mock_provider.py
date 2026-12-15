"""Deterministic mock providers for development and tests.

Mock providers are always identified as MOCK in their response ``provider``
field and are disabled when ``APP_ENV=production``.
"""

import asyncio
import hashlib

from app.core.config import settings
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
from app.providers.errors import ProviderNotConfigured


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

    supports_streaming = True

    async def generate_stream(self, request: ProviderRequest):
        """Deterministic chunked stream for demos/E2E (no network calls).

        A small delay between chunks keeps the Stop button testable; the
        gateway treats this exactly like any other provider stream.
        """
        if not self.is_configured():
            raise ProviderNotConfigured(
                "Mock providers are disabled in production",
                provider=self.provider_name,
            )
        response = await self.generate(request)
        text = response.choices[0].message.content
        chunks = [text[index : index + 16] for index in range(0, len(text), 16)] or [""]
        for index, chunk in enumerate(chunks):
            if index:
                await asyncio.sleep(0.04)
            yield ProviderStreamEvent(
                type=StreamEventType.DELTA,
                provider=self.provider_name,
                model=response.model,
                response_id=response.id,
                content=chunk,
                role="assistant" if index == 0 else None,
            )
        prompt = " ".join(
            message.content if isinstance(message.content, str) else ""
            for message in request.messages
        )
        usage = ProviderUsage(
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max(1, len(text) // 4),
            total_tokens=max(1, len(prompt) // 4) + max(1, len(text) // 4),
        )
        yield ProviderStreamEvent(
            type=StreamEventType.USAGE,
            provider=self.provider_name,
            model=response.model,
            response_id=response.id,
            usage=usage,
        )
        yield ProviderStreamEvent(
            type=StreamEventType.DONE,
            provider=self.provider_name,
            model=response.model,
            response_id=response.id,
        )
