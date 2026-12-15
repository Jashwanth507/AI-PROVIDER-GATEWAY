# Frontend API Contract (Admin + User dashboards)

Date: 2026-12-15 · Generated from `frontend/openapi.json` (exported from the running
FastAPI app at commit `cdef858`) plus the hand-written UI guidance below.
TypeScript types: `frontend/src/api/types.ts` (generated with `openapi-typescript`).

## 1. Base URL, CORS and frontend environment

- Local API base URL: `http://127.0.0.1:8000` (uvicorn `app.main:app`).
- CORS: browser origins are limited to `CORS_ORIGINS` (default
  `http://localhost:5173,http://localhost:3000`). Allowed request headers:
  `Authorization`, `Content-Type`, `Idempotency-Key`, `x-api-key`. Allowed
  methods: GET, POST, PATCH, DELETE, OPTIONS. Wildcard origins are refused in
  production (startup validation).
- Frontend env (placeholders only, never secrets):

```env
VITE_API_BASE_URL=http://localhost:8000
VITE_APP_NAME=AI Provider Gateway
```

- API docs UI: `GET /docs` (Swagger), `GET /redoc`, machine spec
  `GET /openapi.json`.

## 2. Authentication flow

1. **Register** `POST /auth/register` with
   `{"name","email","password","tenant_name"}` (password ≥ 8 chars, letters +
   digits). Creates a tenant + DEVELOPER user.
2. **Login** `POST /auth/login` with `{"email","password"}` →
   `{"access_token","token_type":"bearer","expires_in"}` (default 30 min).
3. Send `Authorization: Bearer <access_token>` on every dashboard call.
4. **Current user** `GET /auth/me` → id, email, name, role, tenant summary.
5. **Roles**: `DEVELOPER` (user dashboard) and `SUPER_ADMIN` (admin
   dashboard). Every `/admin/*` route returns **403** for non-admins (the UI
   must hide admin navigation for developers, but the backend is the real
   gate).
6. **API keys vs JWT**: the `aig_live_…` keys are for the gateway endpoints
   (`/v1/chat/completions`, `/v1/responses`, `/v1/messages`, `/v1/models`,
   request inspection, wallet read). Dashboard JWT is for `/auth/*`,
   `/api-keys`, `/admin/*`. The playground can authenticate with either a
   dashboard JWT or an API key (`Authorization: Bearer aig_live_…`, or
   `x-api-key` for the Messages endpoint).
7. Token handling: keep the JWT in memory (or sessionStorage); on **401**
   clear it and redirect to login. There is no refresh-token endpoint.

## 3. Screen → endpoint map

### Admin screens (SUPER_ADMIN only)

| Screen | Endpoints | Status |
|---|---|---|
| Dashboard / overview | `GET /admin/analytics/overview`, `GET /admin/operations/overview`, `GET /admin/pricing/readiness` | Ready |
| Users management | — (no admin users API) | **Missing** (§6) |
| Tenants management | — (no admin tenants API) | **Missing** (§6) |
| Providers | `GET /admin/providers`, `POST /admin/providers/sync` | Ready (read + sync only) |
| Models / catalogue | `GET /admin/models`, `POST /admin/models`, `PATCH /admin/models/{model_id}` | Ready |
| Pricing | `POST /admin/pricing`, `GET /admin/pricing/{model_id}`, `GET /admin/pricing/readiness` | Ready |
| Wallets | `GET /admin/wallets`, `GET /admin/wallets/{tenant_id}`, `POST /admin/wallets/{tenant_id}/credits`, `POST /admin/wallets/{tenant_id}/adjustments` | Ready |
| Transactions / ledger | `GET /admin/wallets/{tenant_id}/transactions` | Ready |
| Routing rules | — (routing rules are DB-administered) | **Missing** (§6) |
| Analytics | `GET /admin/analytics/{overview,usage,models,providers,errors,latency}` | Ready |
| Reconciliation | `GET /admin/billing/reconciliation`, `GET …/{gateway_request_id}`, `POST …/{gateway_request_id}/{settle,release,keep-pending}` | Ready |
| Audit logs | — | **Missing** (§6) |
| Operations / alerts | `GET /admin/operations/overview`, `POST /admin/operations/stale-reservations/mark-reconciliation`, `POST /admin/alerts/test`, `POST /admin/alerts/evaluate`, `GET /metrics`, `GET /health/live`, `GET /health/ready` | Ready |
| Payments | `GET /admin/payments` | Ready |

### User screens (any authenticated tenant user)

| Screen | Endpoints | Status |
|---|---|---|
| Dashboard | `GET /v1/wallet`, `GET /v1/models` | Ready |
| API keys | `GET /api-keys`, `POST /api-keys`, `DELETE /api-keys/{key_id}` | Ready (plaintext shown once on create) |
| Wallet | `GET /v1/wallet`, `GET /v1/wallet/reservations`, `GET /v1/wallet/transactions` | Ready |
| Payments / top-ups | `POST /v1/wallet/topups`, `GET /v1/wallet/topups` | Ready code; **Razorpay keys not configured** (top-up returns 503 until configured) |
| Models | `GET /v1/models` (filters: `capability`, `streaming`) | Ready |
| Playground | `POST /v1/chat/completions`, `POST /v1/responses`, `POST /v1/messages` (all support `stream: true`) | Ready |
| Usage | — (tenant analytics endpoint does not exist; admin-only analytics) | **Missing** (§6) |
| Requests | `GET /v1/requests/{request_id}` | Ready |
| Billing / history | `GET /v1/wallet/transactions`, `GET /v1/wallet/topups`, `GET /v1/payments/webhook/razorpay` is provider-only (never call it) | Partial — **no invoices API** (§6) |
| Settings | `GET /auth/me` | Partial — **no profile/password update** (§6) |
| Webhooks (outgoing) | `GET /v1/webhooks`, `POST /v1/webhooks`, `DELETE /v1/webhooks/{endpoint_id}` | Ready (secret returned once) |

## 4. Streaming (SSE)

All three generation endpoints stream Server-Sent Events when the request
body contains `"stream": true`.

### Chat Completions (`POST /v1/chat/completions`)

OpenAI-compatible SSE: each frame is `data: <json>\n\n`, where `<json>` is a
chat chunk (`choices[0].delta.content`, `finish_reason`, optionally
`usage`). The stream ends with:

```
data: [DONE]
```

`[DONE]` is emitted **only after** final billing state is recorded. If the
stream fails, the server sends a final `data: {"error": {...}, "request_id":
"gw_..."}` frame instead of `[DONE]`.

### Responses (`POST /v1/responses`)

OpenAI Responses-style events (`event:` lines with JSON `data:`):
`response.created`, `response.output_item.added`,
`response.content_part.added`, `response.output_text.delta`,
`response.completed` (or `response.failed` on error).

### Messages (`POST /v1/messages`)

Anthropic-style events: `message_start`, `content_block_start`,
`content_block_delta`, `content_block_stop`, `message_delta`, `message_stop`.

### Frontend consumption (fetch + ReadableStream)

```ts
export async function streamChat(
  baseUrl: string,
  apiKey: string,
  body: unknown,
  onDelta: (text: string) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(`${baseUrl}/v1/chat/completions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey}`,
    },
    body: JSON.stringify({ ...body, stream: true }),
    signal,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}: ${await response.text()}`);

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      for (const line of frame.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const data = line.slice(6);
        if (data === "[DONE]") return;
        const chunk = JSON.parse(data);
        if (chunk.error) throw new Error(chunk.error.message);
        onDelta(chunk.choices?.[0]?.delta?.content ?? "");
      }
    }
  }
}
```

- **Stop generation**: call `controller.abort()`. The backend detects the
  disconnect, finalizes the billing record synchronously before closing the
  upstream stream (no leaked reservation), and the wallet is settled for the
  tokens actually used.
- **Final usage and cost**: the authoritative per-request token counts,
  `developer_charge`, `billing_status` and `currency` are stored server-side
  and returned by `GET /v1/requests/{gateway_request_id}` after the stream
  ends. Do not compute cost in the UI from chunks.

## 5. Error format and UI behaviour

Error envelope (all JSON endpoints):

```json
{
  "error": {
    "message": "Human-readable message",
    "type": "invalid_request_error | authentication_error | rate_limit_error | server_error",
    "param": null,
    "code": "machine_readable_code"
  },
  "request_id": "gw_0123456789abcdef"
}
```

The same id is in the `X-Request-Id` / `X-Gateway-Request-Id` response
headers (show it in error toasts for support).

| Status | Meaning | UI behaviour |
|---|---|---|
| 401 | Missing/invalid JWT or API key | Clear token, redirect to login |
| 402 | `spend_limit_reached` / insufficient wallet balance | Show top-up prompt |
| 403 | Admin-only route, revoked key, `ip_not_allowed`, missing scope | Hide action / explain |
| 404 | Unknown id (tenant-scoped: never reveals other tenants) | Empty state |
| 409 | Conflict (e.g. top-up currency mismatch) | Explain and refresh |
| 422 | Validation error (FastAPI detail array) | Field-level errors |
| 429 | Rate limited | Honour `Retry-After` header and back off |
| 5xx | Server/provider error | Retry with backoff; show `request_id` |

### Pagination and conventions

- List endpoints take `limit` (1–100 for top-ups, 1–200 for admin payments)
  and `offset`, and return plain JSON arrays ordered newest first.
- Ids are UUIDs (tenant/wallet/order/key) except gateway request ids
  (`gw_…`, string) used by request inspection.
- Money is JSON decimal in major units (INR), currency `INR`; storage is
  `Numeric(18,6)`.
- Time fields are ISO-8601 UTC with timezone.

## 6. Missing APIs for screens (proposed shape)

| Screen need | Proposed endpoint | Notes |
|---|---|---|
| Admin users list/detail | `GET /admin/users?tenant_id=&limit=&offset=`, `PATCH /admin/users/{id}` (role/status) | Not implemented; needs admin UI + tests |
| Admin tenants list/detail | `GET /admin/tenants`, `GET /admin/tenants/{id}` | Not implemented |
| Routing rules admin | `GET/POST /admin/routing-rules`, `PATCH/DELETE /admin/routing-rules/{id}` | Rules exist in DB only |
| Audit logs | `GET /admin/audit-logs?actor=&action=&limit=&offset=` | No dedicated audit table; reconciliation actions live in `api_requests.routing_metadata.reconciliation_actions` |
| Invoices | `GET /v1/invoices`, `GET /v1/invoices/{id}` | No invoice model; payment history is the only receipt data today |
| Tenant usage analytics | `GET /v1/analytics/usage` (same filters as admin, forced to own tenant) | Admin analytics exists only |
| Profile update / password change | `PATCH /auth/me`, `POST /auth/change-password` | Only `GET /auth/me` exists |
| Playground saved prompts | `GET/POST /v1/playground/prompts` | Not implemented; keep client-side until backend exists |

Until these exist, the corresponding screens must show an honest
"not available yet" state rather than inventing data.

## 7. Endpoint reference (generated from openapi.json)

Every operation below is taken from the exported spec; schema names come from
`frontend/openapi.json` and the generated types in `frontend/src/api/types.ts`.

#### `POST /admin/alerts/evaluate`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"alerts": []}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /admin/alerts/test`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"name": "name", "severity": "severity", "delivered": false, "destination_configured": false, "suppressed_cooldown": false, "attempts": 0}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/errors`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string))
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"total_requests": 0, "timeout_count": 0, "timeout_rate": 0.0, "by_error_type": [], "by_status_code": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/latency`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string))
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"count": 0, "average_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "by_provider": [], "by_model": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/models`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"model_name": "model-name", "requests": 0, "successful_requests": 0, "failed_requests": 0, "interrupted_requests": 0, "success_rate": 0.0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "average_latency_ms": 0.0, "developer_charges_by_currency": [], "provider_costs_by_currency": []}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/overview`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string))
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"total_requests": 0, "successful_requests": 0, "failed_requests": 0, "interrupted_requests": 0, "streaming_requests": 0, "non_streaming_requests": 0, "success_rate": 0.0, "failure_rate": 0.0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "average_latency_ms": 0.0, "developer_charges_by_currency": [], "provider_costs_by_currency": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/providers`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"provider_name": "provider-name", "requests": 0, "successful_requests": 0, "failed_requests": 0, "interrupted_requests": 0, "success_rate": 0.0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "average_latency_ms": 0.0, "developer_charges_by_currency": [], "provider_costs_by_currency": []}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/analytics/usage`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `api_key_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `provider` (query, anyOf(string)), `model` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"provider_name": "provider-name", "model_name": "model-name", "currency": "currency", "requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "developer_charges": "developer-charges", "provider_costs": "provider-costs", "provider_cost_unknown_count": 0}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/audit-logs`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `actor` (query, anyOf(string)), `action` (query, anyOf(string)), `target_type` (query, anyOf(string)), `target_id` (query, anyOf(string)), `start` (query, anyOf(string)), `end` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "actor_user_id": "00000000-0000-0000-0000-000000000000", "actor_email": "actor-email", "action": "action", "target_type": "target-type", "target_id": "target-id", "before": {}, "after": {}, "request_id": "request-id", "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/billing/reconciliation`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"request_id": "request-id", "tenant_id": "00000000-0000-0000-0000-000000000000", "billing_status": "billing-status", "requested_model": "requested-model", "served_model": "served-model", "reservation_id": "00000000-0000-0000-0000-000000000000", "developer_charge": "developer-charge", "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/billing/reconciliation/{gateway_request_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `gateway_request_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"request_id": "request-id", "tenant_id": "00000000-0000-0000-0000-000000000000", "requested_model": "requested-model", "served_model": "served-model", "provider_name": "provider-name", "status_code": 0, "stream_status": "stream-status", "billing_status": "billing-status", "reservation_id": "00000000-0000-0000-0000-000000000000", "reservation_amount": "reservation-amount", "reservation_status": "reservation-status", "reservation_outstanding": false, "currency": "currency", "developer_charge": "developer-charge"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/billing/reconciliation/{gateway_request_id}/keep-pending`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `gateway_request_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"reason": "reason"}`
- Response 200/201 JSON (shape): `{"request_id": "request-id", "action": "action", "billing_status": "billing-status", "idempotent": false, "ledger_reference": "00000000-0000-0000-0000-000000000000", "message": "message"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/billing/reconciliation/{gateway_request_id}/release`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `gateway_request_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"reason": "reason", "evidence": "evidence", "confirm": false}`
- Response 200/201 JSON (shape): `{"request_id": "request-id", "action": "action", "billing_status": "billing-status", "idempotent": false, "ledger_reference": "00000000-0000-0000-0000-000000000000", "message": "message"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/billing/reconciliation/{gateway_request_id}/settle`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `gateway_request_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"reason": "reason", "expected_usage_record_id": "00000000-0000-0000-0000-000000000000", "confirm": false}`
- Response 200/201 JSON (shape): `{"request_id": "request-id", "action": "action", "billing_status": "billing-status", "idempotent": false, "ledger_reference": "00000000-0000-0000-0000-000000000000", "message": "message"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/models`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "provider_id": "00000000-0000-0000-0000-000000000000", "provider_name": "provider-name", "provider_type": "provider-type", "provider_is_mock": false, "model_name": "model-name", "public_model_id": "public-model-id", "display_name": "display-name", "description": "description", "capabilities": [], "input_modalities": [], "output_modalities": [], "context_window": 0, "max_output_tokens": 0}]`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /admin/models`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"provider_id": "00000000-0000-0000-0000-000000000000", "model_name": "model-name", "display_name": "display-name"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "provider_id": "00000000-0000-0000-0000-000000000000", "provider_name": "provider-name", "provider_type": "provider-type", "provider_is_mock": false, "model_name": "model-name", "public_model_id": "public-model-id", "display_name": "display-name", "description": "description", "capabilities": [], "input_modalities": [], "output_modalities": [], "context_window": 0, "max_output_tokens": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `PATCH /admin/models/{model_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `model_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"display_name": "display-name", "public_model_id": "public-model-id", "capabilities": [], "input_modalities": [], "output_modalities": [], "context_window": 0, "max_output_tokens": 0, "input_price": 0.0, "output_price": 0.0, "supports_streaming": false, "is_active": false}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "provider_id": "00000000-0000-0000-0000-000000000000", "provider_name": "provider-name", "provider_type": "provider-type", "provider_is_mock": false, "model_name": "model-name", "public_model_id": "public-model-id", "display_name": "display-name", "description": "description", "capabilities": [], "input_modalities": [], "output_modalities": [], "context_window": 0, "max_output_tokens": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/operations/overview`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `stale_minutes` (query, integer)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"reconciliation_required_count": 0, "oldest_reconciliation_at": "oldest-reconciliation-at", "pending_reservations_count": 0, "failed_transactions_count": 0, "stale_reservations": [], "circuit_breakers": {}}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/operations/stale-reservations/mark-reconciliation`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"older_than_minutes": 0, "limit": 0}`
- Response 200/201 JSON (shape): `{"marked": 0, "request_ids": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/payments`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `tenant_id` (query, anyOf(string)), `status` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "provider": "provider", "provider_order_id": "provider-order-id", "receipt": "receipt", "amount_minor": 0, "amount": "amount", "currency": "currency", "status": "status", "created_at": "2026-01-01T00:00:00Z", "paid_at": "2026-01-01T00:00:00Z", "tenant_id": "00000000-0000-0000-0000-000000000000", "user_id": "00000000-0000-0000-0000-000000000000", "provider_payment_id": "provider-payment-id", "failure_reason": "failure-reason"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/pricing`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"model_id": "00000000-0000-0000-0000-000000000000", "input_price_per_million": 0.0, "output_price_per_million": 0.0}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "model_id": "00000000-0000-0000-0000-000000000000", "currency": "currency", "input_price_per_million": "input-price-per-million", "output_price_per_million": "output-price-per-million", "version": 0, "effective_from": "2026-01-01T00:00:00Z", "effective_to": "2026-01-01T00:00:00Z", "is_active": false}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/pricing/readiness`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /admin/pricing/{model_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `model_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "model_id": "00000000-0000-0000-0000-000000000000", "currency": "currency", "input_price_per_million": "input-price-per-million", "output_price_per_million": "output-price-per-million", "version": 0, "effective_from": "2026-01-01T00:00:00Z", "effective_to": "2026-01-01T00:00:00Z", "is_active": false}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/providers`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "provider_type": "provider-type", "status": "status", "is_mock": false, "priority": 0, "last_synced_at": "2026-01-01T00:00:00Z"}]`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /admin/providers/sync`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"results": []}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /admin/routing`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"default_strategy": "default-strategy", "enabled": false, "updated_at": "2026-01-01T00:00:00Z", "models": []}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `PUT /admin/routing`

- Auth: **Bearer JWT** · Tag: `admin`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"default_strategy": "priority", "enabled": false}`
- Response 200/201 JSON (shape): `{"default_strategy": "default-strategy", "enabled": false, "updated_at": "2026-01-01T00:00:00Z", "models": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/tenants`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `search` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug", "status": "status", "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/tenants/{tenant_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug", "status": "status", "created_at": "2026-01-01T00:00:00Z", "wallet": {"id": "00000000-0000-0000-0000-000000000000", "balance": "balance", "reserved_balance": "reserved-balance", "available_balance": "available-balance", "currency": "currency", "status": "status"}, "api_keys": [], "usage": {"total_requests": 0, "total_tokens": 0, "developer_charges_by_currency": []}}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `PATCH /admin/tenants/{tenant_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"status": "active"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug", "status": "status", "created_at": "2026-01-01T00:00:00Z"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/users`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `search` (query, anyOf(string)), `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "email": "email", "full_name": "full-name", "role": "role", "status": "status", "tenant_id": "00000000-0000-0000-0000-000000000000", "tenant_name": "tenant-name", "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/wallets`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "tenant_id": "00000000-0000-0000-0000-000000000000", "balance": "balance", "reserved_balance": "reserved-balance", "available_balance": "available-balance", "total_credited": "total-credited", "total_debited": "total-debited", "currency": "currency", "status": "status", "updated_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/wallets/{tenant_id}`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "tenant_id": "00000000-0000-0000-0000-000000000000", "balance": "balance", "reserved_balance": "reserved-balance", "available_balance": "available-balance", "total_credited": "total-credited", "total_debited": "total-debited", "currency": "currency", "status": "status", "updated_at": "2026-01-01T00:00:00Z"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/wallets/{tenant_id}/adjustments`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"amount": 0.0, "reason": "reason", "operation_id": "operation-id"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "transaction_type": "transaction-type", "amount": "amount", "balance_before": "balance-before", "balance_after": "balance-after", "status": "status", "reference_id": "reference-id", "description": "description", "created_at": "2026-01-01T00:00:00Z"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /admin/wallets/{tenant_id}/credits`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"amount": 0.0, "reason": "reason", "operation_id": "operation-id"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "transaction_type": "transaction-type", "amount": "amount", "balance_before": "balance-before", "balance_after": "balance-after", "status": "status", "reference_id": "reference-id", "description": "description", "created_at": "2026-01-01T00:00:00Z"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/wallets/{tenant_id}/transactions`

- Auth: **Bearer JWT** · Tag: `admin`
- Path params: `tenant_id` (path, string)
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `{"data": [], "limit": 0, "offset": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/webhook-deliveries`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "endpoint_id": "00000000-0000-0000-0000-000000000000", "tenant_id": "00000000-0000-0000-0000-000000000000", "tenant_name": "tenant-name", "event_type": "event-type", "status": "status", "attempts": 0, "last_error": "last-error", "delivered_at": "2026-01-01T00:00:00Z", "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /admin/webhooks`

- Auth: **Bearer JWT** · Tag: `admin`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "tenant_id": "00000000-0000-0000-0000-000000000000", "tenant_name": "tenant-name", "url": "url", "events": [], "enabled": false, "created_at": "2026-01-01T00:00:00Z", "delivery_count": 0}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /api-keys`

- Auth: **Bearer JWT** · Tag: `api-keys`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "key_prefix": "key-prefix", "scopes": [], "daily_spend_cap": "daily-spend-cap", "monthly_spend_cap": "monthly-spend-cap", "allowed_ips": [], "created_at": "2026-01-01T00:00:00Z", "expires_at": "2026-01-01T00:00:00Z", "revoked_at": "2026-01-01T00:00:00Z", "last_used_at": "2026-01-01T00:00:00Z", "is_active": false, "user_id": "00000000-0000-0000-0000-000000000000"}]`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /api-keys`

- Auth: **Bearer JWT** · Tag: `api-keys`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"name": "name"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "key_prefix": "key-prefix", "scopes": [], "daily_spend_cap": "daily-spend-cap", "monthly_spend_cap": "monthly-spend-cap", "allowed_ips": [], "created_at": "2026-01-01T00:00:00Z", "expires_at": "2026-01-01T00:00:00Z", "revoked_at": "2026-01-01T00:00:00Z", "last_used_at": "2026-01-01T00:00:00Z", "is_active": false, "user_id": "00000000-0000-0000-0000-000000000000", "api_key": "api-key"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `DELETE /api-keys/{key_id}`

- Auth: **Bearer JWT** · Tag: `api-keys`
- Path params: `key_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "name": "name", "key_prefix": "key-prefix", "scopes": [], "daily_spend_cap": "daily-spend-cap", "monthly_spend_cap": "monthly-spend-cap", "allowed_ips": [], "created_at": "2026-01-01T00:00:00Z", "expires_at": "2026-01-01T00:00:00Z", "revoked_at": "2026-01-01T00:00:00Z", "last_used_at": "2026-01-01T00:00:00Z", "is_active": false, "user_id": "00000000-0000-0000-0000-000000000000"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /auth/change-password`

- Auth: **Bearer JWT** · Tag: `auth`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"current_password": "current-password", "new_password": "new-password"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /auth/login`

- Auth: **public** · Tag: `auth`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"email": "user@example.com", "password": "password"}`
- Response 200/201 JSON (shape): `{"access_token": "access-token", "token_type": "token-type", "expires_in": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /auth/me`

- Auth: **Bearer JWT** · Tag: `auth`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "email": "email", "full_name": "full-name", "role": "role", "status": "status", "created_at": "2026-01-01T00:00:00Z", "tenant": {"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug"}}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `PATCH /auth/me`

- Auth: **Bearer JWT** · Tag: `auth`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"name": "name"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "email": "email", "full_name": "full-name", "role": "role", "status": "status", "created_at": "2026-01-01T00:00:00Z", "tenant": {"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug"}}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /auth/register`

- Auth: **public** · Tag: `auth`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"name": "name", "email": "user@example.com", "password": "password", "tenant_name": "tenant-name"}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "email": "email", "full_name": "full-name", "role": "role", "status": "status", "created_at": "2026-01-01T00:00:00Z", "tenant": {"id": "00000000-0000-0000-0000-000000000000", "name": "name", "slug": "slug"}}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /health`

- Auth: **public** · Tag: `health`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"status": "status", "service": "service", "version": "version", "environment": "environment"}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /health/db`

- Auth: **public** · Tag: `health`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"status": "status", "database": "database"}`
- Errors: 503 + standard 401/403/429/500 envelopes

#### `GET /health/live`

- Auth: **public** · Tag: `health`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"status": "status", "service": "service", "version": "version", "environment": "environment"}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /health/ready`

- Auth: **public** · Tag: `health`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"status": "status", "service": "service", "version": "version", "environment": "environment", "timestamp": "timestamp", "components": {}}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /metrics`

- Auth: **public** · Tag: `observability`
- Pagination: none (full list or single object)
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /v1/chat/completions`

- Auth: **Bearer JWT** · Tag: `gateway`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"model": "model", "messages": []}`
- Response 200/201 JSON (shape): `{"id": "id", "object": "object", "created": 0, "model": "model", "choices": [], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /v1/messages`

- Auth: **Bearer JWT** · Tag: `messages`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"model": "model", "messages": [], "max_tokens": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /v1/models`

- Auth: **Bearer JWT** · Tag: `models`
- Query params: `capability` (query, anyOf(string)), `streaming` (query, anyOf(boolean))
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"object": "object", "data": []}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /v1/payments/webhook/razorpay`

- Auth: **public** · Tag: `payments`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"received": false, "status": "status", "credited": false}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /v1/requests/{request_id}`

- Auth: **Bearer JWT** · Tag: `requests`
- Path params: `request_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"request": {"request_id": "request-id", "tenant_id": "00000000-0000-0000-0000-000000000000", "api_key_id": "00000000-0000-0000-0000-000000000000", "requested_model": "requested-model", "served_model": "served-model", "provider_name": "provider-name", "status_code": 0, "stream_status": "stream-status", "billing_status": "billing-status", "developer_charge": "developer-charge", "currency": "currency", "pricing_version": 0, "latency_ms": 0, "error_type": "error-type"}, "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_tokens": 0, "total_cost": "total-cost", "provider_to`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /v1/responses`

- Auth: **Bearer JWT** · Tag: `responses`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"model": "model", "input": "input"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /v1/wallet`

- Auth: **Bearer JWT** · Tag: `wallet`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "tenant_id": "00000000-0000-0000-0000-000000000000", "balance": "balance", "reserved_balance": "reserved-balance", "available_balance": "available-balance", "total_credited": "total-credited", "total_debited": "total-debited", "currency": "currency", "status": "status", "updated_at": "2026-01-01T00:00:00Z"}`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `GET /v1/wallet/reservations`

- Auth: **Bearer JWT** · Tag: `wallet`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `{"data": [], "limit": 0, "offset": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `POST /v1/wallet/topups`

- Auth: **Bearer JWT** · Tag: `payments`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"amount": 0.0}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "provider": "provider", "provider_order_id": "provider-order-id", "receipt": "receipt", "amount_minor": 0, "amount": "amount", "currency": "currency", "status": "status", "created_at": "2026-01-01T00:00:00Z", "paid_at": "2026-01-01T00:00:00Z", "key_id": "key-id"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /v1/wallet/topups`

- Auth: **Bearer JWT** · Tag: `payments`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "provider": "provider", "provider_order_id": "provider-order-id", "receipt": "receipt", "amount_minor": 0, "amount": "amount", "currency": "currency", "status": "status", "created_at": "2026-01-01T00:00:00Z", "paid_at": "2026-01-01T00:00:00Z"}]`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /v1/wallet/transactions`

- Auth: **Bearer JWT** · Tag: `wallet`
- Query params: `limit` (query, integer), `offset` (query, integer)
- Pagination: `limit`/`offset` query params
- Response 200/201 JSON (shape): `{"data": [], "limit": 0, "offset": 0}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `GET /v1/webhooks`

- Auth: **Bearer JWT** · Tag: `webhooks`
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `[{"id": "00000000-0000-0000-0000-000000000000", "url": "url", "events": [], "enabled": false, "created_at": "2026-01-01T00:00:00Z"}]`
- Errors: none declared + standard 401/403/429/500 envelopes

#### `POST /v1/webhooks`

- Auth: **Bearer JWT** · Tag: `webhooks`
- Pagination: none (full list or single object)
- Request JSON (required fields): `{"url": "url", "events": []}`
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "url": "url", "events": [], "enabled": false, "created_at": "2026-01-01T00:00:00Z", "secret": "secret"}`
- Errors: 422 + standard 401/403/429/500 envelopes

#### `DELETE /v1/webhooks/{endpoint_id}`

- Auth: **Bearer JWT** · Tag: `webhooks`
- Path params: `endpoint_id` (path, string)
- Pagination: none (full list or single object)
- Response 200/201 JSON (shape): `{"id": "00000000-0000-0000-0000-000000000000", "url": "url", "events": [], "enabled": false, "created_at": "2026-01-01T00:00:00Z"}`
- Errors: 422 + standard 401/403/429/500 envelopes

