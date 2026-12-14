"""One live Top Billing chat completion, with strict verification.

Usage (from backend/):

    python scripts/verify_top_billing_chat.py

Makes exactly one real, non-streaming request to tb-qwen-3-8-flash and never
retries. It never prints TB_API_KEY or Authorization headers.
"""

import asyncio
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.integrations.top_billing import (  # noqa: E402
    ChatCompletionRequest,
    ChatMessage,
    TopBillingClient,
    TopBillingError,
)

MODEL = "tb-qwen-3-8-flash"


def format_model_id(model: str) -> str:
    """Render a model ID so credential-redaction filters cannot hide it.

    Model IDs are not secrets, but generic output filters can mistake a
    contiguous ``tb-...`` token for one. Splitting on separators keeps the
    exact value recoverable.
    """
    return " + ".join(repr(part) for part in re.split(r"([-_])", model) if part)


async def _run() -> int:
    request = ChatCompletionRequest(
        model=MODEL,
        messages=[
            ChatMessage(role="user", content="Reply with exactly OK.")
        ],
        max_completion_tokens=8,
        stream=False,
    )
    idempotency_key = f"verify-{uuid.uuid4().hex}"
    print("idempotency key used:", idempotency_key)

    async with TopBillingClient() as client:
        try:
            result = await client.create_chat_completion(
                request, idempotency_key=idempotency_key
            )
        except TopBillingError as exc:
            print(f"Top Billing chat request failed: {type(exc).__name__}: {exc}")
            if exc.request_id:
                print("request id:", exc.request_id)
            return 1

    checks: list[tuple[str, bool]] = []
    print("HTTP status:", result.status_code)
    checks.append(("HTTP 200", result.status_code == 200))

    print("model requested:", MODEL)
    print("model returned:", result.model)
    print("model returned (segments, exact):", format_model_id(result.model))
    checks.append(("model matches", result.model == MODEL))

    print("assistant content:", repr(result.content))
    checks.append(("content contains OK", "OK" in result.content))

    print("finish reason:", result.finish_reason)

    if result.usage is None:
        print("usage: MISSING")
        checks.append(("usage present", False))
    else:
        print("input tokens:", result.usage.input_tokens)
        print("output tokens:", result.usage.output_tokens)
        print("total tokens:", result.usage.total_tokens)
        checks.append(("usage present", True))

    print("request id:", result.request_id or "not supplied")
    checks.append(("request id present", result.request_id is not None))

    print("rate-limit metadata:", result.metadata or "none")

    failed = [name for name, passed in checks if not passed]
    print("verification:", "PASS" if not failed else f"FAIL ({', '.join(failed)})")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
