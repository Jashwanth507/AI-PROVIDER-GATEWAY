"""FastAPI dependency that assembles the provider registry."""

from fastapi import Depends

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.dependency import get_top_billing_client
from app.providers.anthropic import AnthropicProvider
from app.providers.gemini import GeminiProvider
from app.providers.openai import OpenAIProvider
from app.providers.registry import ProviderRegistry
from app.providers.topbilling import TopBillingProvider


def get_provider_registry(
    top_billing: TopBillingClient = Depends(get_top_billing_client),
) -> ProviderRegistry:
    """One registry per request; no global mutable state."""
    return ProviderRegistry(
        [
            TopBillingProvider(top_billing),
            GeminiProvider(),
            OpenAIProvider(),
            AnthropicProvider(),
        ]
    )


def get_gemini_provider() -> GeminiProvider:
    return GeminiProvider()
