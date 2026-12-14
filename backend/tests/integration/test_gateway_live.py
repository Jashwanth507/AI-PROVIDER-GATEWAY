"""Opt-in live gateway test. This consumes Top Billing credits and never runs
by default.

Prerequisites: the FastAPI server is running on port 8000 and you have a
developer API key with the ``gateway:invoke`` scope.

    $env:RUN_LIVE_GATEWAY_TEST = "1"
    $env:GATEWAY_TEST_API_KEY = "aig_live_..."
    $env:GATEWAY_TEST_MODEL = "tb-qwen-3-8-flash"
    python -m pytest tests/integration/test_gateway_live.py -m live -s

The developer key is never printed.
"""

import os

import httpx
import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_GATEWAY_TEST") != "1",
        reason="live gateway test is opt-in (consumes Top Billing credits)",
    ),
]

BASE_URL = os.getenv("GATEWAY_BASE_URL", "http://127.0.0.1:8000")


def test_live_gateway_chat_completion() -> None:
    api_key = os.getenv("GATEWAY_TEST_API_KEY")
    model = os.getenv("GATEWAY_TEST_MODEL")
    if not api_key or not model:
        pytest.skip("GATEWAY_TEST_API_KEY and GATEWAY_TEST_MODEL are required")

    response = httpx.post(
        f"{BASE_URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [
                {"role": "user", "content": "Reply with exactly OK."}
            ],
            "max_completion_tokens": 8,
            "stream": False,
        },
        timeout=60,
    )

    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body["choices"][0]["message"]["content"]
    assert body["usage"]["total_tokens"] > 0

    print("served model:", body["model"])
    print("usage:", body["usage"])
    print("gateway request id:", response.headers.get("x-gateway-request-id"))
    print("upstream request id:", response.headers.get("x-upstream-request-id"))
