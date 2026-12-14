"""Opt-in live streaming test. Consumes Top Billing credits; never runs by default.

Prerequisites: the FastAPI server is running on port 8000 and you have a
developer API key with ``gateway:invoke`` plus a streaming-capable model.

    $env:RUN_LIVE_STREAM_TEST = "1"
    $env:GATEWAY_TEST_API_KEY = "aig_live_..."
    $env:GATEWAY_TEST_MODEL = "tb-qwen-3-8-flash"
    python -m pytest tests/integration/test_gateway_stream_live.py -m live -s

No retry is performed. The developer key is never printed.
"""

import os

import httpx
import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_STREAM_TEST") != "1",
        reason="live streaming test is opt-in (consumes Top Billing credits)",
    ),
]

BASE_URL = os.getenv("GATEWAY_BASE_URL", "http://127.0.0.1:8000")


def test_live_streaming_chat_completion() -> None:
    api_key = os.getenv("GATEWAY_TEST_API_KEY")
    model = os.getenv("GATEWAY_TEST_MODEL")
    if not api_key or not model:
        pytest.skip("GATEWAY_TEST_API_KEY and GATEWAY_TEST_MODEL are required")

    events: list[str] = []
    saw_done = False

    with httpx.stream(
        "POST",
        f"{BASE_URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [
                {"role": "user", "content": "Count from 1 to 3, briefly."}
            ],
            "max_completion_tokens": 16,
            "stream": True,
        },
        timeout=60,
    ) as response:
        assert response.status_code == 200, response.read()[:500]
        assert response.headers["content-type"].startswith("text/event-stream")

        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            events.append(line)
            if line == "data: [DONE]":
                saw_done = True
                break

    print("events received:", len(events))
    print("[DONE] received:", saw_done)
    assert len(events) > 1
    assert saw_done
