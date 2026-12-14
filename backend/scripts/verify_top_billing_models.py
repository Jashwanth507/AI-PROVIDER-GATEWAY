"""Local Top Billing model-listing verification.

Usage (from backend/):

    python scripts/verify_top_billing_models.py

Makes one live GET /v1/models request. It never prints TB_API_KEY.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.integrations.top_billing import (  # noqa: E402
    TopBillingClient,
    TopBillingError,
)


async def _run() -> int:
    async with TopBillingClient() as client:
        try:
            result = await client.list_all_models()
        except TopBillingError as exc:
            print(f"Top Billing request failed: {type(exc).__name__}: {exc}")
            if exc.request_id:
                print(f"request id: {exc.request_id}")
            return 1

    print(f"HTTP status: {result.status_code}")
    print("authentication: succeeded")
    print(f"request id: {result.request_id or 'not supplied'}")
    print(f"models returned: {len(result.models)}")
    print(f"has_more: {result.has_more}")
    for model in result.models:
        capabilities = ", ".join(model.capabilities) or "none"
        print(
            f"- {model.id} | {model.display_name or 'no display name'} "
            f"| capabilities: {capabilities}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
