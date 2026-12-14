# Streaming

The unified API supports genuine incremental Server-Sent Event (SSE) streaming
for providers that implement it.

## Endpoint

```
POST /v1/chat/completions
Authorization: Bearer aig_live_<prefix>_<secret>
Content-Type: application/json

{"model": "tb-qwen-3-8-flash", "messages": [...], "stream": true}
```

Developer API-key authentication and the `gateway:invoke` scope are required,
exactly as for non-streaming requests.

## Supported streaming providers

| Provider | Streaming |
|---|---|
| Top Billing | Yes (real upstream SSE forwarded incrementally) |
| Gemini | Yes (SSE normalized; mocked tests only, not live-verified) |
| OpenAI | Yes (SSE, usage requested) |
| Anthropic | Yes (Messages SSE normalized) |

A provider/model without streaming capability is rejected with HTTP 400
`model_streaming_unsupported` or `provider_streaming_unsupported` **before**
any upstream request.

## SSE event format

The gateway forwards Top Billing's OpenAI-compatible `chat.completion.chunk`
objects unchanged (ids, model, choices, deltas, finish reasons, usage), then
terminates with:

```
data: [DONE]
```

Keep-alive/comment lines are forwarded as comments. A final usage chunk
(`choices: []`, `usage: {...}`) is forwarded when the upstream supplies it
(the client requests `stream_options.include_usage`).

An error after the stream has started is sent as:

```
data: {"error": {"message": "...", "type": "...", "param": null, "code": "..."}, "request_id": "gw_..."}
```

## Client example

```bash
curl -N -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer aig_live_<prefix>_<secret>" \
  -H "Content-Type: application/json" \
  -d '{"model":"tb-qwen-3-8-flash","messages":[{"role":"user","content":"Say OK."}],"max_completion_tokens":16,"stream":true}'
```

`-N` disables curl buffering.

## Correlation and headers

- `X-Gateway-Request-Id` (`gw_...`) on every response.
- `X-Upstream-Request-Id` when Top Billing supplied `x-request-id`.
- Response headers include `Cache-Control: no-cache`,
  `Connection: keep-alive` and `X-Accel-Buffering: no`.

## Usage tracking

- The `api_requests` row is committed **before** provider output is awaited
  (`stream_status = started`).
- On completion the row is finalized in an independent short session:
  `stream_status = completed`, `usage_complete = true` when a final usage
  chunk arrived.
- At most one `usage_records` row per gateway request (enforced by a unique
  index on `request_id`). Token counts are the provider's actual values; no
  usage row is invented when the final usage chunk is missing.
- `stream_status = interrupted` when the stream ends without `[DONE]` or the
  client disconnects; `failed` for mid-stream errors.
- Costs remain `NULL`: no pricing or wallet settlement is applied in this
  phase.

## Client disconnect and cancellation

When the client disconnects, the response generator is closed, the upstream
`httpx` response is closed (`try/finally`), the pooled connection is released,
and the request is finalized as interrupted. If authoritative usage was
received before the disconnect it is persisted; otherwise no usage is written.
No background task or database session is left open.

Top Billing may charge tokens generated before a disconnect. Do not repeatedly
test disconnects against the live API; mocked streams cover cancellation.

## `[DONE]` behaviour

`[DONE]` is forwarded as the final event. A stream that ends without it is
treated as interrupted, not completed.

## Current billing limitations

Wallet reservation, settlement, pricing versions and developer charges are
**not implemented yet** (Phase E). Streaming records usage only. The platform's
Top Billing charge and the developer's charge are separate financial events.

## Testing

Default suite (mocked, no paid calls):

```powershell
cd ai-provider-gateway/backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

One optional live streaming check (only when you explicitly authorize the cost):

```powershell
$env:RUN_LIVE_STREAM_TEST = "1"
$env:GATEWAY_TEST_API_KEY = "aig_live_<prefix>_<secret>"
$env:GATEWAY_TEST_MODEL = "tb-qwen-3-8-flash"
python -m pytest tests/integration/test_gateway_stream_live.py -m live -s
```
