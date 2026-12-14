"""Top Billing integration: client, wire schemas and domain errors."""

from app.integrations.top_billing.client import TopBillingClient
from app.integrations.top_billing.errors import (
    TopBillingAPIError,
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
    ChatCompletionRequest,
    ChatCompletionResult,
    ChatMessage,
    ModelInfo,
    ModelListResult,
    TokenUsage,
)

__all__ = [
    "ChatCompletionRequest",
    "ChatCompletionResult",
    "ChatMessage",
    "ModelInfo",
    "ModelListResult",
    "TokenUsage",
    "TopBillingAPIError",
    "TopBillingAuthenticationError",
    "TopBillingClient",
    "TopBillingConnectionError",
    "TopBillingError",
    "TopBillingInsufficientCreditError",
    "TopBillingInvalidResponseError",
    "TopBillingModelNotFoundError",
    "TopBillingNotConfiguredError",
    "TopBillingPermissionError",
    "TopBillingRateLimitError",
    "TopBillingServerError",
    "TopBillingTimeoutError",
]
