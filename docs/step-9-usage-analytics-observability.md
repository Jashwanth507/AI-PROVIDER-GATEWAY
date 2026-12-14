# Step 9 — Usage Tracking, Analytics and Observability

**STEP 9 — COMPLETED** · Date: 2026-12-14 · Alembic head (unchanged):
`d1777fae1e0b` · Production data modified: **none** · Live paid calls: **none**
in this step (provider usage evidence carried from Steps 6–8 live runs).

Statuses: `VERIFIED` · `IMPLEMENTED BUT UNVERIFIED` · `FAILED` ·
`BLOCKED — APPROVAL REQUIRED` · `NOT CONFIGURED` · `NOT APPLICABLE`

## Existing tracking architecture (audit outcome)

Usage tracking already existed end-to-end and was reused, not rebuilt:

- **`api_requests`** (one row per gateway request): gateway request id,
  tenant, API key, user, requested/served model, provider name, upstream
  request id, HTTP status, `latency_ms`, `error_type`, routing metadata
  (strategy + attempts), `stream_status`
  (`started/completed/interrupted/failed`), `usage_complete`,
  `billing_status` (`reserved/settled/released/reconciliation_required`),
  reservation/settlement ids, `developer_charge`, `currency`,
  `pricing_version`, `created_at`. Successful, failed, interrupted and
  reconciliation-required outcomes are distinguished by
  `(status_code, stream_status, billing_status)`.
- **`usage_records`** (provider-reported usage): unique `request_id`
  (no duplicates), tenant/api-key/provider/model identity, upstream id,
  input/output/total tokens (DB check `total = input + output`),
  developer costs, provider-cost columns, currency, pricing version.
  Missing upstream usage produces **no row** — unknown is never fabricated
  as zero (missing-usage streams stay `reconciliation_required`).
- **Lifecycle**: non-streaming records request+usage atomically with
  settlement; streaming records a `started/reserved` row up front and
  finalizes from an independent session (usage, costs, stream/billing
  status); failures record sanitized rows; reconciliation actions are
  audited in `routing_metadata`. Estimated tokens are used only for the
  reservation estimate and are never stored as actual usage.
- **Logging**: stdout logging with consistent format, secrets/prompts
  excluded by design; logs are the operational complement to the DB
  records above (no separate metrics system existed or was added).
- **Analytics APIs**: none existed — implemented this step (below).

Field mapping to Phase 2 requirements: every required field is recorded
except a stored completion timestamp and a stored usage-source column;
both are represented without schema change — completion = `created_at +
latency_ms` (measured duration), usage source = `provider` iff a usage row
exists, else unknown. **Status: VERIFIED** with those documented derivations
(no migration was necessary or performed).

## Provider usage and cost tracking

- **Top Billing**: non-streaming and streaming usage extraction verified
  live (Step 6); cached prompt tokens now normalized from
  `prompt_tokens_details.cached_tokens` into `ProviderUsage.cached_tokens`.
- **Gemini**: `usageMetadata` extraction (prompt/candidates/total plus
  `cachedContentTokenCount` → `cached_tokens`) in both modes, verified
  live in Steps 6–8.
- **Cached tokens**: normalized by adapters but **not persisted** — there
  is no column for them (adding one would need a migration); they also do
  not affect billing (input tokens billed as reported). Status:
  `IMPLEMENTED BUT UNVERIFIED` at the persistence layer (documented
  limitation; extraction itself is unit-covered by adapter tests).
- **Provider vs developer cost separation (fixed this step)**: the
  `provider_*_cost` columns existed but were never populated. The gateway
  now computes provider costs from the same versioned price row's
  `provider_*_cost_per_million` rates (`calculate_provider_cost` /
  `calculate_token_cost`, Decimal, 6dp) in both recording paths:
  non-streaming via the resolved `ModelPrice`; streaming via rates
  snapshotted into `StreamBilling` at reservation time. Unconfigured
  provider rates leave the corresponding cost **NULL (unknown)** — totals
  are only known when both components are known. Developer charges are
  unaffected. Regression-tested end-to-end through the mock gateway
  (developer ₹0.000220 vs provider ₹0.000110 recorded distinctly) and at
  the calculation unit level.
- OpenAI/Anthropic: adapters extract usage identically in shape, but
  providers remain **NOT CONFIGURED** (no keys; no live calls made).

## Analytics aggregation (`app/services/analytics.py`)

All aggregations are SQL `count/sum/avg/group-by` over
`api_requests` (+ 1:1 join to `usage_records` on
`request_id` + `tenant_id`), indexed by existing
`(tenant_id, created_at)` indexes, tenant-scoped whenever a tenant filter
is given. Latency percentiles are computed from the filtered
`latency_ms` values (portable across SQLite/PostgreSQL).

- **Request analytics**: total, successful (2xx non-streaming or stream
  `completed`), failed (≥400 or stream `failed`), interrupted, streaming
  vs non-streaming, success/failure rates (null on empty sets). **VERIFIED**
- **Token analytics**: input/output/total sums overall and grouped
  provider-wise, model-wise (served model), tenant-wise (scope filter),
  all from provider-reported usage rows only. **VERIFIED**
- **Cost analytics**: developer charges and provider costs summed
  **per currency, never combined**; margin (`developer − provider`)
  reported only for currencies where both are known; unknown-cost counts
  (`requests_without_usage`, `usage_without_developer_cost`,
  `provider_cost_unknown_count`) reported instead of zeros. **VERIFIED**
- **Performance analytics**: average latency overall and by provider/model;
  median and p95 overall; error rate via failure rate; timeout rate
  (`error_type` containing “timeout”) in the errors view. **VERIFIED**

## Analytics APIs (`/admin/analytics/*`, super-admin only)

| Endpoint | Response |
|---|---|
| `GET /admin/analytics/overview` | Request counts/rates, token totals, avg latency, charges/provider-costs/margin by currency, unknown-cost counts |
| `GET /admin/analytics/usage` | Provider×model×currency token usage breakdown (paginated: `limit`/`offset`) |
| `GET /admin/analytics/providers` | Per-provider requests, success/failure/interrupted, rates, tokens, avg latency, charges by currency (paginated) |
| `GET /admin/analytics/models` | Same per served model (paginated) |
| `GET /admin/analytics/latency` | Avg/median/p95 overall + avg/count by provider and by model |
| `GET /admin/analytics/errors` | Counts by error type and HTTP status, timeout count/rate |

Common filters: `tenant_id` (super-admin scope narrowing; service layer is
tenant-scoped by construction and tested directly), `start`/`end`
(inclusive, UTC-normalized, `end >= start` and span ≤ 366 days enforced
with 422), `provider`, `model`. Empty datasets return zeros/null rates and
empty lists — never errors. No endpoint returns API keys, hashes, secrets,
prompts or per-request payloads. **Status: VERIFIED** (auth 401/403 tests,
tenant-filter test, validation tests).

## Security checks

- Every endpoint depends on `require_super_admin` (DB role, not token
  claims); tenant JWTs get 403, API keys/anonymous 401: **VERIFIED**.
- Tenant isolation: aggregates filter by `ApiRequest.tenant_id` whenever
  scoped; global admin view is super-admin-only by design. **VERIFIED**
- No secrets in responses/logs (tested: no `api_key` material in payloads;
  gateway logging unchanged and secret-free by construction). **VERIFIED**

## Test results (2026-12-14, Python 3.12 venv)

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Analytics tests (new, `tests/test_analytics.py`) | 10 | 0 | 0 |
| Analytics + gateway chat/stream + provider adapters targeted | 92 | 0 | 0 |
| PostgreSQL wallet concurrency (disposable PG 16.2) | 11 | 0 | 0 |
| Full backend suite (disposable PG configured) | **342** | 0 | 4 |

Full-suite skips: 2 live opt-ins, 2 Supabase-connection opt-ins. New tests
cover overview counts/rates/token totals, currency separation and margin
rules, unknown-cost counting, breakdown grouping/pagination, latency
avg/median/p95, error/timeout rates, date-range validation, empty-dataset
safety, super-admin/API-key authorization, tenant filtering, provider-cost
calculation (known/partial/unknown rates) and gateway recording of
provider vs developer costs.

## Remaining limitations

- **Cached tokens are normalized but not persisted** (no column; would
  require a migration). Analytics therefore cannot report cached-token
  volume historically. `IMPLEMENTED BUT UNVERIFIED` (persistence).
- **Completion timestamp is derived** (`created_at + latency_ms`), not a
  stored column; sub-millisecond precision is bounded by the stored
  millisecond latency. Acceptable for analytics; a stored column would
  need a migration.
- **Latency percentiles are computed in Python** over the filtered values
  (portable SQLite/PostgreSQL). Fine at current scale; a future
  high-volume deployment may prefer SQL `percentile_cont` on PostgreSQL.
- **Provider costs are only as complete as admin-configured provider
  rates** (`model_prices.provider_*_cost_per_million`); unconfigured rates
  correctly surface as unknown counts, and production currently has no
  active prices at all (unchanged this step).
- **No tenant-facing analytics endpoint was added**: the specified
  endpoints are all super-admin `/admin/analytics/*`; tenant scoping is
  enforced in the service layer (and via the admin `tenant_id` filter)
  should a tenant-facing surface be approved later.
- OpenAI/Anthropic remain **NOT CONFIGURED** (optional).

## Completion

Phase 2 tracking verified (with two documented derivations), Phase 3
provider usage/cost separation completed and verified live-carried,
Phase 4 aggregations and Phase 5 APIs implemented and tested, security
verified, full regression green: **STEP 9 — COMPLETED**.
