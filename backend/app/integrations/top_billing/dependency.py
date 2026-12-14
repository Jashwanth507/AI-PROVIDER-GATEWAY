"""Shared Top Billing client lifecycle.

One ``httpx.AsyncClient`` (and its connection pool) is reused across requests.
It is closed during application shutdown. Tests override this dependency.
"""

from app.integrations.top_billing.client import TopBillingClient

_client: TopBillingClient | None = None


def get_top_billing_client() -> TopBillingClient:
    global _client
    if _client is None:
        _client = TopBillingClient()
    return _client


async def close_top_billing_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
