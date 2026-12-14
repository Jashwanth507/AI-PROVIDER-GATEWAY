# Step 8 — Intelligent Routing and Fallback

**STEP 8 — COMPLETED** · Date: 2026-12-14 · Alembic head (unchanged):
`d1777fae1e0b` · Production data modified: **none** · Live paid calls: **none**
in this step (all evidence from mocked-provider tests, disposable
PostgreSQL, and the previously verified live runs of Steps 6–7).

Statuses: `VERIFIED` · `IMPLEMENTED BUT UNVERIFIED` · `FAILED` ·
`BLOCKED — APPROVAL REQUIRED` · `NOT CONFIGURED` · `NOT APPLICABLE`

## Routing architecture

Existing engine audited and reused (`app/routing/engine.py`); no rebuild.
Per request, `RoutingEngine.resolve_candidates` joins catalogue
`models` → `providers`, matches the requested id against `model_name` or
`public_model_id`, then filters: active model → active provider →
required capabilities ⊆ model capabilities → provider type registered →
provider configured (`ProviderRegistry.is_configured`) → mock excluded in
production. Per-tenant active `routing_rules` map (model, provider) pairs
to a strategy + priority (default: `PRIORITY` at provider priority).
Execution (`execute` / `open_stream`) records every attempt
(`RouteAttempt`: provider, model, success, error type, latency) into
request `routing_metadata`. Circuit breakers are process-wide per provider
type (`app/routing/health.py`, thresholds from settings: 5 failures /
30s recovery), wired in `app/routing/dependencies.py`.

## Model resolution — VERIFIED

Unknown model → sanitized `model_not_found` (400); exists but inactive →
`model_disabled` (400); provider disabled/unconfigured/unregistered →
excluded, `no_eligible_provider` (503) when none remain; capability
mismatch → excluded before selection; correct adapter is the candidate's
own provider adapter, invoked with the candidate's `model_name`.
Mock providers cannot serve production requests (hard exclusion when
`APP_ENV=production`). Errors are mapped in `chat_gateway` to sanitized
`GatewayError`s — no provider bodies, headers or secrets are exposed.

## Routing strategies

Ordering is deterministic: primary sort keys are followed by
`(rule_priority, provider.priority, provider_type, model_name)` tie-breaks
(tie-break hardening added this step; semantics otherwise unchanged).

- **Priority** — lowest rule/provider priority first; ineligible providers
  skipped; deterministic. **VERIFIED**
- **Cheapest** (fixed this step) — previously ordered by legacy catalogue
  `input_price`/`output_price` columns, could select providers with unknown
  pricing, and compared prices without currency or versioning. Now orders
  by the **active versioned `model_prices`** developer price
  (input + output per million, exact `Decimal`): candidates without an
  active price are excluded from cheapest selection; if none are priced the
  request fails closed (`pricing_not_configured`, 503 via routing error
  mapping); comparison happens within a single currency (chosen
  deterministically); ties break deterministically. Cheapest applies when
  all candidates carry the `CHEAPEST` rule (established semantics kept).
  **VERIFIED** (tests prove versioned prices win over contradictory legacy
  columns, unpriced candidates are never called, all-unpriced rejects,
  ties are deterministic).
- **Explicit** (fixed this step) — an active explicit rule restricts
  candidates to the pinned provider(s). Previously, if the pinned provider
  was ineligible, resolution silently fell through to unrelated providers.
  Now any explicit rule on an active model with no surviving explicit
  candidate fails closed (`explicit_provider_unavailable`, 503) — for
  disabled **and** unconfigured pins. **VERIFIED**

## Fallback rules — VERIFIED

- Runs only when the selected primary's strategy is `FALLBACK` (explicit
  per-tenant rule); otherwise exactly one attempt.
- Candidates are the already-filtered eligible set for the same requested
  model + capabilities; attempts bounded by `routing_max_attempts`
  (default 3, settings) and by the chain length.
- Duplicate provider types are attempted at most once (`seen_providers`).
- Retryable failures only: rate-limit (429) and unavailable codes
  connection-error / server-error / insufficient-credit. Authentication,
  invalid-request and all other errors stop immediately.
- **Ambiguous timeouts are never retried** (`ProviderTimeoutError` is
  non-retryable; the explicit timeout break is retained as defense in
  depth) — the reservation is retained for reconciliation instead.
- Every attempt is recorded; the final error is the last provider error
  mapped sanitized, or `all_providers_failed`. Strategy + attempts are
  persisted in request `routing_metadata` for both success and failure
  paths.
- Streaming never falls back (a second paid stream could double-charge);
  streaming capability is pre-checked before any upstream call.

## Circuit breaker — VERIFIED

Per-provider-type, process-wide: `CLOSED` → `OPEN` after
`failure_threshold` consecutive failures (default 5) → after
`recovery_timeout` (default 30s) one `HALF_OPEN` probe
(`half_open_max_calls=1`) → success closes, failure reopens. Open circuits
are skipped during execution (fallback may try the next eligible provider)
and rejected with `circuit_open` (503) for streaming. State is isolated per
provider type — one provider's failures never block another. This step
added internal locking around state mutation/registry access (concurrent
failure counting is now exact; half-open admits exactly one concurrent
probe — both regression-tested with barrier-synchronized threads).
Known inherent limitation (documented in code): state is per-process, so
multi-worker deployments have one breaker set per worker.

## Streaming and billing interaction — VERIFIED

Routing completes before provider invocation; gateway reserves **once**
before calling the selected provider (fallback attempts reuse the single
reservation — no duplicate holds). Success settles exactly once against
the served provider's usage (atomic commit, Step 6/7 e2e evidence).
Confirmed non-billable failures release the reservation; timeouts and
ambiguous outcomes retain it as `reconciliation_required` with an audit
trail. Interrupted streams finalize via the disconnect-aware stream
generator (finalize-before-close, disconnect polling + watchdog from the
Step 6 fixes); `[DONE]` is emitted only after successful finalization.
Streaming selects the primary candidate only — no fallback, hence no
duplicate-charge risk.

## Security controls — VERIFIED

- Tenant isolation: rules are queried per-tenant (`tenant_id` from the
  authenticated API key context); a regression test proves tenant A's
  explicit pin does not affect tenant B's resolution.
- API keys authenticate and scope-check (`gateway:invoke`) before routing;
  tenant identity comes from DB records only.
- Routing-rule configuration is database-backed data; resolution honors
  only active rules for the requesting tenant. There is **no admin CRUD
  API for routing rules** (see Limitations) — rules are managed as
  database rows, so no tenant/developer surface can set them.
- No provider secrets in logs/responses (sanitized errors, attempt
  metadata contains provider/model/error-type/latency only); bounded
  attempts and configured httpx/provider timeouts; safe all-providers-down
  behavior (sanitized 503, reservation released or held per ambiguity
  rules); missing pricing metadata rejects safely in cheapest mode and at
  the gateway pricing gate (`pricing_not_configured`) in all modes.

## Test results (2026-12-14, Python 3.12 venv)

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Routing tests (`tests/test_routing.py`, incl. 11 new) | 26 | 0 | 0 |
| Gateway chat + streaming targeted | 81 combined with routing run* | 0 | 0 |
| PostgreSQL wallet concurrency (disposable PG 16.2) | 11 | 0 | 0 |
| Full backend suite (disposable PG configured) | **332** | 0 | 4 |

\* `test_routing.py` + `test_gateway_chat.py` + `test_gateway_stream.py`
combined run: 81 passed. Full-suite skips: 2 live opt-ins (no paid calls in
this step) and 2 Supabase-connection opt-ins (`TEST_DATABASE_URL` unset).
New coverage this step: cheapest (versioned-price selection, unpriced
exclusion, all-unpriced rejection, deterministic tie-break), explicit
(pinning, disabled-pin fail-closed, unconfigured-pin fail-closed),
fallback-disabled, fallback attempt bound, tenant-scoped rules, breaker
concurrent counting and single half-open probe. Pre-existing coverage
retained: priority, capability filter, unconfigured/disabled rejection,
fallback success, no-fallback on auth/invalid errors, timeout no-retry,
duplicate-provider suppression, breaker open/half-open/closed transitions.

## Defects found and fixed

1. **Cheapest used legacy price columns** and could select providers with
   unknown pricing; no currency/version discipline. → Active versioned
   `model_prices`, unpriced excluded, single-currency deterministic order.
2. **Explicit pin silently substituted** when the pinned provider was
   unavailable. → Fail-closed `explicit_provider_unavailable`.
3. **Non-deterministic tie-breaking** in priority/explicit ordering
   (DB row order). → Deterministic provider/model tie-breaks.
4. **Circuit breaker state mutated without synchronization** (concurrent
   failure counting / half-open admission races). → Internal locking +
   concurrency regression tests.

No other defects found; strategy semantics otherwise unchanged.

## Known limitations

- **No admin API for routing rules** (`IMPLEMENTED BUT UNVERIFIED` as a
  management surface): rules are created via database rows only. Resolution
  honors them correctly and tenant-scoped, but there is no
  super-admin CRUD endpoint to manage them through the API.
- **Circuit breaker is per-process** (documented in code): multi-worker
  deployments do not share breaker state; thresholds are settings-based
  (5 / 30s), not per-provider configurable.
- **Cheapest mode requires all candidates to carry the CHEAPEST rule**
  (established semantics): mixed rule sets fall back to priority ordering.
  Currency selection in cheapest mode is deterministic but single-currency:
  candidates priced in other currencies are not compared against the chosen
  currency group.
- **Streaming has no fallback by design** (double-charge safety); a
  streaming-compatible primary is required or the request is rejected
  before any upstream call.
- Dead code note: the explicit `ProviderTimeoutError` break in the
  fallback loop is unreachable because timeouts are already non-retryable;
  retained as defense in depth.
- OpenAI/Anthropic remain **NOT CONFIGURED** (optional, Step 6/7);
  production routing rules/prices were not modified in this step.

## Completion

All Step 8 acceptance criteria pass for the configured providers
(resolution, all strategies, safe explicit fallback, breaker verified,
no ambiguous retries, streaming/billing correctness, tenant isolation,
full regression): **STEP 8 — COMPLETED**.
