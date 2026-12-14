# Unified API

OpenAI-compatible chat completions through the AI Provider Gateway.

## 1. Endpoint

```
POST http://127.0.0.1:8000/v1/chat/completions
```

Local development base URL: `http://127.0.0.1:8000/v1`.

## 2. Authentication

Use a **developer API key** (created through `/api-keys` with a JWT), not the
JWT itself and never the server-side Top Billing key:

```
Authorization: Bearer aig_live_<prefix>_<secret>
```

Keys are stored only as SHA-256 hashes. Invalid, expired, revoked keys, or keys
whose user/tenant is inactive return `401`.

## 3. Required scope

`gateway:invoke`. A key without it returns `403 insufficient_scope`.

## 4. Supported request parameters

| Field | Type | Notes |
|---|---|---|
| `model` | string | Required, 1–128 chars, valid model identifier |
| `messages` | array | Required, 1–100 messages; roles `system`, `developer`, `user`, `assistant`, `tool` |
| `temperature` | number | Optional, 0–2 |
| `max_completion_tokens` | integer | Optional, 1–32768 |
| `stream` | boolean | Optional; currently must be `false` |

Message `content` may be a non-empty string or a list of content parts (text and
image parts). Limits: 100,000 characters per message, 200,000 total, request
body 1 MiB. Unknown fields (for example `n`, `top_k`, `tenant_id`) are rejected
with `422` rather than silently ignored.

The optional `Idempotency-Key` header (1–128 chars of `A-Z a-z 0-9 . _ : -`) is
forwarded to Top Billing for non-streaming requests; otherwise the gateway
generates one.

## 5. Example request

```bash
curl -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer aig_live_<prefix>_<secret>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "tb-qwen-3-8-flash",
    "messages": [{"role": "user", "content": "Explain artificial intelligence in simple words."}],
    "temperature": 0.7,
    "max_completion_tokens": 100,
    "stream": false
  }'
```

## 6. Example response

```json
{
  "id": "chatcmpl-...",
  "object": "chat.completion",
  "created": 1700000000,
  "model": "tb-qwen-3-8-flash",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "AI is software that learns patterns..."},
      "finish_reason": "stop"
    }
  ],
  "usage": {"prompt_tokens": 18, "completion_tokens": 24, "total_tokens": 42}
}
```

`id`, `created`, `model` and `usage` come from the upstream response; the served
model is never rewritten to match the requested one. Correlation headers:

- `X-Gateway-Request-Id` (`gw_...`)
- `X-Upstream-Request-Id` (Top Billing `x-request-id`, when supplied)
- `X-Usage-Recorded` (`true`/`false`)
- `Retry-After` (on upstream rate limits, when supplied)

## 7. Error responses

All `/v1` errors use the OpenAI shape:

```json
{
  "error": {
    "message": "The requested model is not available",
    "type": "invalid_request_error",
    "param": "model",
    "code": "model_not_found"
  }
}
```

| Status | Code | Meaning |
|---|---|---|
| 400 | `model_not_found` | Upstream does not know the model |
| 400 | `invalid_idempotency_key` | Bad `Idempotency-Key` header |
| 401 | `invalid_api_key` | Missing/invalid/expired/revoked developer key |
| 403 | `insufficient_scope` | Key lacks `gateway:invoke` |
| 413 | `request_too_large` | Body above 1 MiB |
| 422 | `invalid_request` | Schema/parameter validation failed |
| 501 | `streaming_not_supported` | `stream=true` not yet available |
| 502 | `upstream_*` | Upstream auth/permission/credit/server/connection/invalid response |
| 503 | `upstream_rate_limit` | Top Billing rate limited the request |
| 503 | `upstream_not_configured` | Server-side Top Billing key missing |
| 504 | `upstream_timeout` | Upstream timed out |

An invalid **server-side** Top Billing credential is reported as `502`, never as
the developer's `401`.

## 8. Streaming support and limitations

The Top Billing client can aggregate upstream SSE, but the public gateway does
not yet forward incremental streams. `stream=true` returns
`501 streaming_not_supported` and no upstream call is made. Non-streaming
requests are fully supported. True SSE pass-through, client-disconnect
handling and final-usage persistence are planned for a later step.

## 9. Usage tracking

Each successful call writes:

- `api_requests`: gateway request id, upstream request id, tenant, user, API key,
  requested model, served model, provider, HTTP status, latency, error type.
- `usage_records`: tenant, API key, upstream model name, upstream request id,
  input/output/total tokens, and nullable cost columns.

Token counts are the provider-reported values. Cost columns are `NULL`:
pricing/settlement is not implemented yet, and `NULL` means "not charged or
priced", never a zero charge. Failed calls record an `api_requests` row with the
returned status and no usage row. Prompts and completions are not stored.

## 10. Model identification

- The requested model is passed through unchanged; the gateway keeps no
  hardcoded model list.
- The upstream served model is preserved in the response and stored in
  `served_model` (with `requested_model` recorded separately). A mismatch is
  logged as a safe warning, without prompt content.
- If Top Billing returns `404` for the model, the gateway returns
  `400 model_not_found`.

## 11. Testing with PowerShell

```powershell
$base = "http://127.0.0.1:8000"

# Register a tenant + owner (writes a real database record)
Invoke-RestMethod -Method Post -Uri "$base/auth/register" -ContentType 'application/json' `
  -Body '{"name":"Ada","email":"ada@example.com","password":"StrongPass123","tenant_name":"Analytical Engines"}'

# Log in
$login = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' `
  -Body '{"email":"ada@example.com","password":"StrongPass123"}'
$jwt = $login.access_token

# Create a developer API key with gateway:invoke
$key = Invoke-RestMethod -Method Post -Uri "$base/api-keys" `
  -Headers @{ Authorization = "Bearer $jwt" } -ContentType 'application/json' `
  -Body '{"name":"local","scopes":["gateway:invoke"]}'
$devKey = $key.api_key

# Chat
Invoke-RestMethod -Method Post -Uri "$base/v1/chat/completions" `
  -Headers @{ Authorization = "Bearer $devKey" } -ContentType 'application/json' `
  -Body '{"model":"tb-qwen-3-8-flash","messages":[{"role":"user","content":"Reply with exactly OK."}],"max_completion_tokens":16}'
```

## 12. Testing with Swagger UI

1. Open <http://127.0.0.1:8000/docs>.
2. `POST /auth/register` → *Try it out* → send name/email/password/tenant_name.
3. `POST /auth/login` → copy `access_token`.
4. Click **Authorize**, paste the JWT (no `Bearer ` prefix), authorize.
5. `POST /api-keys` → scopes `["gateway:invoke"]` → copy `api_key` (shown once).
6. Click **Authorize** again and replace the JWT with the developer API key.
7. `POST /v1/chat/completions` → *Try it out* → send the example body → *Execute*.

## 13. OpenAI-compatible clients

```python
from openai import OpenAI

client = OpenAI(
    api_key="aig_live_<prefix>_<secret>",
    base_url="http://127.0.0.1:8000/v1",
)

response = client.chat.completions.create(
    model="tb-qwen-3-8-flash",
    messages=[{"role": "user", "content": "Reply with exactly OK."}],
    max_completion_tokens=16,
)
print(response.choices[0].message.content)
```

Only the supported subset above is accepted; tool calling, `n > 1`, logprobs
and other unsupported fields are rejected by the gateway.
