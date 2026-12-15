# ARCHITECTURE

System design of the AI Provider Gateway: request pipeline, components,
database tables, routing rules and billing rules. Companion documents:
`docs/SPEC.md`, `docs/frontend-api-contract.md`, `docs/database-architecture.md`.

![Architecture diagram](assets/architecture.svg)

## 1. Request pipeline

Middleware is added in `app/main.py`; Starlette wraps each new layer around the
previous one, so the effective order for a request is:

1. **SecurityHeadersMiddleware** (outermost) — baseline headers
   (`X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`,
   `Content-Security-Policy`; HSTS only behind HTTPS with
   `SECURITY_HSTS_ENABLED=true`).
2. **CORSMiddleware** — explicit origins from `CORS_ORIGINS`; wildcard origins
   force `allow_credentials=false`; allowed headers include `Authorization`,
   `Content-Type`, `Idempotency-Key`, `x-api-key`.
3. **RateLimitMiddleware** — fixed-window buckets by API key / JWT subject /
   client IP (and a stricter `/auth/*` IP bucket) with `429` +
   `Retry-After` + `X-RateLimit-*`. Shared counters via Redis when
   `REDIS_URL` is set, otherwise the documented in-memory limiter. Store
   failure: auth routes fail closed; other routes follow
   `RATE_LIMIT_STORE_FAILURE_POLICY` (default open).
4. **RequestContextMiddleware** — assigns `gw_<uuid>` gateway request id,
   sets `X-Gateway-Request-Id` + `X-Request-Id` on every response, publishes
   request id / client IP / forwarded-for in contextvars.
5. **RequestBodyLimitMiddleware** — rejects oversized `/v1/*` JSON bodies
   (`413 request_too_large`).

Then FastAPI routing with dependencies: `get_db` (SQLAlchemy session),
`get_current_user` (JWT → DB user/tenant/role; tenant always from the DB row,
never token claims), `get_api_key_context` (hashed key verification,
revocation/expiry/IP allowlist, scopes, spend caps), `require_scope`,
`require_super_admin`.

Exception handlers normalize errors to the endpoint-shaped envelope
(`openai_error_body` for gateway paths; FastAPI `detail` for dashboard paths)
with `request_id` included.

### Chat request lifecycle (unified gateway)

1. Authenticate API key → tenant/user/scopes.
2. Resolve requested model → provider/model candidates (routing engine).
3. Enforce capability checks (e.g. vision, tools) → `400
   capability_not_supported` before any reservation.
4. Reserve estimated cost from the wallet (row lock; spend caps checked
   reservation-aware; `402` when balance/limit is insufficient).
5. Call the selected provider adapter; on retryable unavailability fall back
   to the next candidate (never retry ambiguous paid calls such as timeouts
   after the upstream accepted the request).
6. Meter usage from provider-reported tokens; compute provider cost and
   developer charge from the active price version.
7. Settle the reservation (charge ≤ reserved; release the remainder) or park
   the request for reconciliation when usage is ambiguous.
8. Persist `api_requests` + `usage_records`; return the normalized response.
   Streaming finalizes billing synchronously before closing the upstream
   stream and only then emits `[DONE]`.

## 2. Components

| Path | Responsibility |
|---|---|
| `app/main.py` | App factory, middleware stack, exception handlers, lifespan (startup validation fails closed in production). |
| `app/api/routes/*` | HTTP surface: auth, api_keys, chat, responses, messages, models, wallet, payments, requests, webhooks, analytics, pricing, reconciliation, operations, metrics, health. |
| `app/core/` | Config (`Settings`), middleware, rate limiting, logging + redaction, error envelopes, SSE helpers. |
| `app/auth/` | JWT create/decode (HS256/384/512 only), dependencies, Argon2id passwords, scopes. |
| `app/security/api_keys.py` | `aig_live_<prefix>_<secret>` generation/parsing, SHA-256 storage, constant-time verification. |
| `app/services/chat_gateway.py` | End-to-end chat orchestration: reserves, provider calls, streaming, metering, settlement, reconciliation parking. |
| `app/services/wallet.py` | Prepaid wallet: Decimal money, row-locked reserve/settle/release, idempotent ledger operations, spend-cap checks. |
| `app/services/pricing.py` + `pricing_readiness.py` | Versioned per-model pricing, developer charge and provider cost; readiness report. |
| `app/services/catalogue.py` | Provider/model catalogue and sync (never re-enables admin-disabled models). |
| `app/services/payments.py` + `payments/razorpay.py` | Razorpay orders, signed webhooks, provider re-fetch, exactly-once wallet crediting. |
| `app/services/reconciliation.py` | Inspect/settle/release/keep-pending queue with audit trail. |
| `app/services/analytics.py`, `operations.py`, `alerting.py`, `webhooks.py`, `metrics.py` | Observability, alert dispatch, tenant webhooks, Prometheus text. |
| `app/routing/` | Candidate selection (priority / cheapest / explicit pin), circuit breaker, fallback safety. |
| `app/providers/` | Adapters: Top Billing, Gemini, OpenAI, Anthropic, mock. |
| `app/models/` + `alembic/versions/` | ORM entities and 9 revisions (single head `8f3d2a5b7c9e`). |
| `frontend/` | React + TypeScript dashboards (Vite). |

External dependencies: Top Billing API (live provider), Gemini/OpenAI/Anthropic
(optional), Supabase PostgreSQL, optional Redis, Prometheus, alert webhook,
tenant webhook endpoints, Razorpay (top-ups).

## 3. Database tables (16 + alembic_version)

| Table | Purpose | Key relations |
|---|---|---|
| `tenants` | Billing/project scope | 1–N users, api_keys, wallets, routing_rules, payments, webhook endpoints |
| `users` | Dashboard accounts (Argon2id password, role, status) | tenant_id → tenants |
| `api_keys` | Hashed gateway keys (prefix, SHA-256 hash, scopes, expiry, revoked_at, IP allowlist JSON, daily/monthly spend caps) | tenant_id, user_id |
| `providers` | Provider catalogue (type, base_url, status, priority, timeout) | 1–N models |
| `models` | Model catalogue (name, display name, capabilities JSON, modalities, legacy prices, context window, streaming, is_active) | provider_id |
| `model_prices` | Versioned Decimal prices per model (input/output per million, currency, developer + provider cost, effective window) | model_id |
| `routing_rules` | Tenant/model/provider routing config (strategy, priority, active) | tenant_id, model_id, provider_id |
| `wallets` | Prepaid balance + reserved balance per tenant (currency, status, totals) | tenant_id (1–1) |
| `transactions` | Immutable ledger: credit / debit / reservation / release / settlement / adjustment, idempotency key, balance before/after | wallet_id, tenant_id |
| `api_requests` | One row per gateway request: ids, model/provider, status, latency, billing status, reservation/settlement refs, developer charge, currency, pricing version | tenant_id, api_key_id, user_id |
| `usage_records` | Provider-reported token usage + developer charge + provider cost (per currency/version) | tenant_id, api_key_id, model_id, provider_id |
| `payments` | Razorpay top-up orders (provider order id unique, amount minor, currency, status, payment id, receipt, idempotency) | tenant_id, wallet_id, user_id |
| `payment_webhook_events` | Verified webhook dedup records (provider event id unique, signature_verified, processed) | payment_id |
| `tenant_webhooks` | Outgoing endpoint (URL, signing secret, events JSON, enabled) | tenant_id |
| `webhook_deliveries` | Append-only delivery attempts (dedup key, payload, status, attempts, last error) | endpoint_id, tenant_id |
| `alembic_version` | Migration head | — |

Money is `Numeric(18,6)` and handled as `Decimal` end to end; API amounts are
decimal strings.

## 4. Routing rules

- Candidates come from active `routing_rules` for the tenant/model (joined with
  active providers and active models).
- Strategies: **priority** (lowest priority value first), **cheapest** (lowest
  active versioned developer price; unpriced candidates excluded;
  single-currency comparison only), **explicit pin** (requested provider/model;
  fails closed when unavailable).
- Circuit breaker per provider: opens after `CIRCUIT_BREAKER_FAILURE_THRESHOLD`
  failures, recovers after `CIRCUIT_BREAKER_RECOVERY_SECONDS`.
- Fallback only for retryable unavailability (`connection errors, 429`, 5xx
  marked retryable); **timeouts and ambiguous failures are never retried**
  because the upstream may already have billed the call.
- Max attempts: `ROUTING_MAX_ATTEMPTS` (default 3).

## 5. Billing rules

- **Reservation**: estimated cost × safety margin, locked wallet row,
  `reserved_balance += amount`; spend caps (key daily/monthly, tenant monthly)
  are checked against settled + in-flight holds inside the same lock
  (IST calendar periods).
- **Settlement**: actual charge from reported tokens × active price version;
  `charge > reserved` raises (never silently over-charges); unused amount is
  released; `balance -= charge`, `reserved_balance -= charge`.
- **Missing/ambiguous usage**: no charge; request marked for reconciliation.
- **Idempotency**: every ledger operation has a unique
  `(tenant_id, idempotency_key)`; retries return the existing transaction.
- **Payments**: wallet credited only from a signature-verified webhook whose
  payment was re-fetched from Razorpay and matches the stored order
  (id/amount/currency/captured), inside the order transition transaction
  (`credit:payment:{order_id}`); duplicates and out-of-order events are safe;
  refunds are recorded without automatic clawback.
- **Invariants** enforced by tests: wallet balance = Σ credits − Σ debits −
  Σ settlements; reserved ≤ balance; no duplicate idempotency keys; no
  orphan settlements; no negative balances.

## 6. Reliability & observability

- Health: `/health/live` (process), `/health/ready` (DB/config/circuit
  components, no secrets), legacy `/health`, `/health/db`.
- Metrics: `/metrics` Prometheus text (token or super-admin), covering HTTP,
  DB pool, rate-limit store, wallet/reconciliation gauges.
- Logs: text or JSON with request correlation and secret redaction.
- Alerts: dispatcher with cooldown, bounded retries, Slack/Discord/Teams/
  generic payload shaping; only delivered when `ALERT_WEBHOOK_URL` is set.
- Tenant webhooks: HMAC-signed outgoing events with dedup and bounded retries.

## 7. Deployment topology

Single FastAPI service (uvicorn, N workers) + PostgreSQL (Supabase) + optional
Redis + Prometheus scraping `/metrics`; the React SPA is served separately.
Docker assets: `backend/Dockerfile`, `compose.prehosting.yml`. Production is
**not** deployed yet (see `docs/deployment-readiness.md`).
