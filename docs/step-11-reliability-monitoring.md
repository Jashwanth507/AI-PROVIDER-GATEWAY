# Step 11 — Reliability, Monitoring & Operational Readiness

**STEP 11 — COMPLETED** (implementation + disposable-environment verification;
production deployment itself remains **UNVERIFIED** — see §20–21) ·
Date: 2026-12-14 · Alembic head (unchanged): `d1777fae1e0b` ·
Production data/config modified: **none** · Live paid calls: **none**.

Statuses: `VERIFIED` (automated/disposable evidence) ·
`IMPLEMENTED BUT UNVERIFIED` · `FAILED` · `BLOCKED — APPROVAL REQUIRED` ·
`NOT CONFIGURED` · `NOT APPLICABLE`. "Production verified" is claimed
nowhere in this document.

## 1. Reliability audit findings (Phase 1)

Existing and reused: lazy engine + `pool_pre_ping`, settings-driven pool
(5 + overflow 10, timeout 30s, recycle 1800s), `/health` + `/health/db`,
startup warnings + graceful lifespan shutdown (Top Billing client close,
engine dispose), circuit breakers (Step 8), streaming disconnect recovery
(Step 6 fixes), wallet/reconciliation safety (Step 10), request/usage
records + Step 9 analytics, body-size limit middleware, sanitized errors.

Missing or incomplete (addressed below): no `/health/live` vs `/ready`
split or component status; no inbound rate limiting; plain-text logging
without correlation fields or redaction; no metrics endpoint; no alerting;
no operations visibility for stuck reservations (rows whose finalizer
never ran stayed `reserved/started`, invisible to the reconciliation
queue); psycopg server-side prepared statements not disabled for
transaction-mode pooling; no security headers; no CI workflow; backup/
restore and deployment/rollback entirely **UNVERIFIED**.

## 2. Health checks

- `GET /health/live` — process liveness only; no dependency checks, always
  200 while serving. **VERIFIED**
- `GET /health/ready` — per-component status (`database`, `configuration`,
  `circuit_breakers` counts by state) + overall status + timestamp +
  service/version/environment. Configured-but-unreachable DB → **503
  `not_ready`**; intentionally unconfigured DB → `degraded` (200, matching
  the app's start-degraded design); open breakers → `degraded`.
  **VERIFIED** (ready/degraded/not-ready paths tested with the DB check
  stubbed; no real credentials involved).
- `GET /health`, `GET /health/db` — legacy shapes preserved for compat.
- Responses contain no URLs, credentials, secrets or stack traces
  (tested). Health checks never call providers. Provider health is
  observable via circuit-breaker state (§6), separately from liveness.

## 3. Database monitoring & connection pool

Settings-driven SQLAlchemy pool: `pool_size`, `max_overflow`,
`pool_timeout` (checkout), `pool_recycle`, `pool_pre_ping` — all env
configurable (`DB_POOL_*`). Sessions are per-request with guaranteed
`close()`; `session_scope` rolls back on exception. Pool exhaustion fails
checkout with a timeout exception (verified against disposable PostgreSQL
with `pool_size=1`: second checkout times out cleanly, first connection
unaffected). **VERIFIED** (disposable).

Pool gauges are exported on `/metrics` when the engine already exists
(checked-out, size+overflow) without ever creating an engine just to
scrape. DB query failures during metric collection degrade to
`gateway_db_up 0` instead of crashing the scrape.

## 4. Supabase pooler compatibility

Production DB was previously audited read-only: PostgreSQL **17.12** via
the Supabase pooler (vs 16.2 disposable loopback used for concurrency).
Compatibility measures **verified by code inspection + disposable tests**:

- psycopg `prepare_threshold=0` now set in engine connect args —
  server-side prepared statements are disabled, removing the
  transaction-pooling hazard where a prepared statement could land on a
  different server connection than the one that created it.
- The application uses no session-level state: no advisory locks, temp
  tables, `SET SESSION`, or long-lived transactions across provider calls
  (grep-verified). Row locks are transaction-scoped (`SELECT FOR UPDATE`
  inside the operation transaction) — transaction-pooling compatible.
- `pool_pre_ping` + recycle guard against stale pooled connections.
- **Not verified**: behavior under production load through the pooler
  (loopback ≠ pooler). Marked **UNVERIFIED** for production load; no
  production configuration was changed.

## 5. Provider reliability

Reuses Step 8 circuit breakers (per-provider, half-open single probe,
locked state) and routing metadata. Provider failures are sanitized,
recorded as attempts, and never crash the gateway; one provider's breaker
does not affect others; per-adapter httpx timeouts respected (Top Billing
5s/30s, Gemini/OpenAI/Anthropic 30s); clients/streams are closed via
context managers and bounded `aclose` (Step 6–8 fixes). **No automatic
retry of ambiguous paid requests** — timeouts remain non-retryable;
fallback only for confirmed-safe error classes under explicit rules.
Breaker state is observable via readiness, `/metrics`, and operations
overview. **VERIFIED** (disposable/unit evidence; live provider behavior
carried from Steps 6–7).

## 6. Rate limiting (implemented, single-process)

In-process fixed-window (60s) middleware (`app/core/rate_limit.py`),
counted once per request at entry (streaming unaffected), dimensions:
`key` (hashed API key), `user` (JWT subject), `ip` (unauthenticated),
plus a stricter `auth_ip` bucket for `/auth/*`. Exceeding → **429** with
sanitized `rate_limited` body and **`Retry-After`** header;
`X-RateLimit-Limit/Remaining` on allowed responses. Limits env-configured
(`RATE_LIMIT_ENABLED`, `RATE_LIMIT_PER_KEY_PER_MINUTE=300`,
`_PER_USER_=300`, `_PER_IP_=600`, `_AUTH_=60`; ≤0 disables a dimension).
Health/metrics/docs paths exempt. Exactness under concurrency verified
(barrier test: limit 5 → exactly 5 of 20 allowed).
Wire-order: runs after request-context assignment, before body-limit and
routing — it cannot bypass auth (identity classification only) or wallet
checks (counted before, enforced independently). **VERIFIED** for a
single process.

**Distributed limitation (explicit)**: counters are per-process memory.
With N workers/instances the effective global limit is limit × N. This is
*not* distributed limiting; exact cross-instance enforcement requires a
shared store (e.g. Redis) — intentionally not introduced (no such
infrastructure exists in this deployment). Revisit when scaling out;
documented here and in deployment-readiness.

## 7. Structured logging

`LOG_FORMAT=json` emits one JSON object per record: `timestamp, level,
logger, message, service, environment, request_id, tenant_id, provider,
model, error_type`. Correlation ids propagate via contextvars
(middleware sets request id; gateway handlers set tenant/provider/model).
Default remains the previous text format. A **redaction filter runs in
both formats** (bearer tokens, `aig_live_` keys, `sk-…`, JWTs,
`password=/secret=/api_key=/token=` assignments, `postgresql://` URLs →
`***REDACTED***`) and flattens newlines against log injection. Levels via
`LOG_LEVEL`. Prompts/secrets are never logged by construction in gateway
code paths (verified in prior steps; redaction is defense-in-depth).
**VERIFIED** (redaction unit test; JSON/text both exercised by suite).

## 8. Metrics (`GET /metrics`)

Prometheus text exposition, dependency-free: `gateway_db_up`,
`gateway_requests_total{outcome}`, `gateway_reconciliation_required_requests`,
`gateway_failed_transactions_total`, `gateway_request_latency_avg_ms`,
`gateway_circuit_consecutive_failures{provider}`,
`gateway_circuit_open{provider}`, pool gauges when the engine exists.
Labels are bounded (outcome/state/provider-type only) — no tenant ids,
keys, request ids, or money values. Auth: `X-Metrics-Token`/bearer match
against `METRICS_TOKEN` when configured, else super-admin JWT required
(401/403 tested). Step 9 business analytics are not duplicated here.
**VERIFIED** (disposable/unit); production scrape wiring is operator work.

## 9. Alerting

`app/services/alerting.py`: `Alert` (name/severity/message/numeric
context), dedup cooldown (`ALERT_COOLDOWN_SECONDS`, default 300s),
webhook adapter active **only** when `ALERT_WEBHOOK_URL` is set (5s
timeout, sanitized payload, URL never logged); otherwise alerts are
logged and reported `delivered=false` — delivery is never claimed without
a destination. Evaluation rules: reconciliation backlog ≥
`ALERT_RECONCILIATION_BACKLOG_THRESHOLD` (100; critical at 2×), stale
reservations > `ALERT_STALE_RESERVATION_MINUTES` (30), failed wallet
transactions > 0, any circuit breaker open, DB query failure (critical).
Endpoints (super-admin): `POST /admin/alerts/test` (safe, customer-free),
`POST /admin/alerts/evaluate` (evaluate + dispatch with cooldown).
**VERIFIED** for interface/cooldown/honest-undelivered behavior;
**no destination is configured**, so no notification has been (or can be)
delivered — **NOT CONFIGURED** for real delivery.

## 10. Resilience, recovery & graceful shutdown

Startup: lazy engine, configuration validation warnings (no secret values
in messages). Shutdown (lifespan): Top Billing client closed, engine
disposed idempotently (tested). Session cleanup on all paths
(`get_db` finally-close, `session_scope` rollback). Cancellation safety:
streaming finalization is synchronous-first (Step 6 fix), disconnect
polling + watchdog complete finalization even when Starlette abandons the
iterator (Step 8 fix); wallet holds are never released speculatively and
ambiguous outcomes remain recoverable via reconciliation. Process kill
mid-stream can still leave `reserved/started` rows — now visible and
actionable via §11 instead of invisible. **VERIFIED** (unit/disposable).

## 11. Operations visibility & stale-reservation sweep

No scheduler exists in this codebase (by design — nothing blindly retries
payments/providers). Visibility is via `GET /admin/operations/overview`
(reconciliation count + oldest, pending reservations, failed transactions,
stale `reserved` list with ages, circuit states). Recovery action:
`POST /admin/operations/stale-reservations/mark-reconciliation`
(super-admin, `older_than_minutes` ≥ 5, bounded `limit`) flips aged
stuck rows to `reconciliation_required` with an audited
`stale_reservation_sweep` entry — ledger untouched, holds preserved,
idempotent (second run marks 0). Resolution thereafter uses the existing
Step 6–10 reconciliation endpoints. **VERIFIED** (seeded-row tests).

## 12. Security configuration

- **Env validation**: `validate_startup_config` reports (level, message)
  without values: production JWT missing (error), DB/TB missing, invalid
  `LOG_FORMAT`, production wildcard CORS, production non-require
  `DB_SSLMODE`. `.env` remains gitignored; `.env.example` placeholders
  only (unchanged). Missing-value behavior otherwise unchanged (fail-closed
  auth when JWT unset). **VERIFIED** (unit test).
- **JWT/auth**: unchanged from Steps 6–10 (DB-backed roles, fail-closed
  without secret, expiry from settings). No rotation performed or needed
  for this step; rotation procedure = set new `JWT_SECRET` env and
  restart (all tokens invalidate) — documented, **operator action**.
- **CORS**: settings-driven origins; wildcard+credentials guard retained;
  production origins must be explicitly listed (validator warns). Frontend
  origins are deployment configuration. **IMPLEMENTED BUT UNVERIFIED**
  (no production frontend deployed here).
- **Security headers**: `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, CSP
  `default-src 'none'; frame-ancestors 'none'; base-uri 'none'` (docs UI
  exempt), `Cache-Control: no-store` on `/admin/*`, HSTS only when
  `SECURITY_HSTS_ENABLED=true` **and** HTTPS scheme. **VERIFIED** (header
  tests; docs pages unaffected by exemption).
- **Permissions**: unchanged — no RLS/grant changes; optional
  future-object SQL from the verification report remains unexecuted
  (`BLOCKED — APPROVAL REQUIRED`).

## 13. Backup & restore

- **Disposable drill VERIFIED (2026-12-14, PG 16.2)**: seeded wallet/
  ledger/request/usage (credit 100 → reserve 60 → settle 10 → balance 90),
  `pg_dump` (31 KB), restored into a second disposable database via psql
  `ON_ERROR_STOP`, verified identical wallet balance/reserved, transaction
  counts, settlement count, usage count, and ledger consistency
  (credits − settlements = balance). Procedure: dump → create empty DB →
  restore → run consistency queries (balance vs ledger sums; counts by
  billing status) → reconnect app with health checks.
- **Production backups: UNVERIFIED.** No backup access/credentials were
  used and no Supabase backup settings were inspected or changed in this
  step; frequency/retention/RPO/RTO for production remain operator-to-
  confirm. **Do not claim production backup readiness from the drill.**
  Required operator action: confirm Supabase backup plan + retention,
  record RPO/RTO, and rehearse a production-backup restore into an
  isolated project/database.

## 14. Deployment & rollback

Documented procedure (not executed against production):

1. Set production env (all `DB_*` with `DB_SSLMODE=require`, strong
   `JWT_SECRET`, provider keys, explicit `CORS_ORIGINS`, chosen
   `LOG_FORMAT`, rate-limit/alert/metrics settings) via the platform's
   secret manager — never commit `.env`.
2. Run migrations deliberately (`alembic upgrade head`) in a maintenance
   window; verify head + `/health/ready`.
3. Start app; confirm `/health/live` + `/health/ready` 200, `/metrics`
   scrape (if used), `/admin/operations/overview` sane.
4. Smoke: authenticated models list + one tiny request on a funded test
   tenant (separate approval for any paid call).
5. Rollback: stop new version, `alembic downgrade <previous>` only where
   revisions support it (verify in staging first), restart previous
   image, re-check readiness. **Rollback remains UNVERIFIED** until
   rehearsed on a disposable/staging database — never improvised in prod.
6. Traffic is only accepted after readiness passes (orchestrator probe).

## 15. CI/CD and quality gates

Added `.github/workflows/ci.yml` (YAML-validated locally): every push/PR
installs deps, byte-compiles, checks `alembic heads`, runs the full
SQLite test suite; a manual `workflow_dispatch` job runs the PostgreSQL
concurrency suite against a disposable service `postgres:16` (never
production). **IMPLEMENTED BUT UNVERIFIED** on GitHub (workflow cannot be
executed from here; no secrets are used by the test job — fixtures inject
their own test secrets). No deployment job exists (deliberate).

## 16. Load & failure testing (actual results)

All in disposable/unit environments; **no production load testing**:

- Concurrent reservations/settlements/credits/release-races, rollback:
  concurrency suite 11/11 on PG 16.2 (Steps 6–10, re-run green).
- Provider timeout/unavailable, ambiguous no-retry: routing + gateway
  suites green (Steps 8/6 mechanisms, re-verified in full suite).
- Client disconnect / provider stream failure / commit failure: streaming
  suite incl. watchdog/polling regression tests green.
- DB unavailable: readiness 503 path tested (stubbed check); pool
  exhaustion: checkout timeout tested on disposable PG.
- Rate limiting: sequential 429 + `Retry-After`, concurrent exactness.
- Duplicate financial attempts: idempotency suites green.
- Application restart/shutdown: dispose-idempotence + lifespan close
  paths tested; full process-restart mid-request remains covered by
  design (stuck-row sweep §11) rather than a kill-test.

## 17. Incident response runbook (summary; full text §19 of repo docs update)

- **App outage**: check `/health/live` vs `/health/ready`; logs (request
  ids); identify last healthy deployment; restart/rollback per §14.
- **DB outage**: readiness + pool gauges on `/metrics`; check pooler/
  credentials (never log them); pending transactions are rolled back by
  PostgreSQL — reservations already committed persist; do not re-drive
  payments; resume via readiness.
- **Provider outage**: breaker states on `/metrics`/operations overview;
  routing falls back only under explicit rules; never retry ambiguous
  paid calls manually without usage evidence.
- **Billing incident**: operations overview → reconciliation queue;
  verify ledger sums vs wallet projection before any manual adjustment;
  use audited credit/adjustment endpoints (never direct balance edits).
- **Security incident**: preserve logs/DB audit trail; rotate affected
  secrets via operator procedure (env update + restart); revoke API keys
  via admin APIs; document timeline. No automatic rotation exists.

## 18. Test results (2026-12-14, Python 3.12 venv)

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Reliability tests (new) | 13 (+1 pool on PG) | 0 | 0 with PG env |
| Concurrency + reliability combined (disposable PG) | 24 | 0 | 0 |
| Full backend suite (disposable PG configured) | **360** | 0 | 4 |

Skips: 2 live opt-ins, 2 Supabase opt-ins. CI YAML validated locally
(`yaml.safe_load`); GitHub execution **UNVERIFIED**.

## 19. Incident response runbook

See §17 summaries; escalation rule: any incident involving wallet
inconsistency, repeated settlement failures, or reconciliation backlog
growth stops automated recovery attempts — preserve evidence (logs,
`api_requests`, ledger), snapshot counts via operations overview, and
reconcile manually through the audited endpoints.

## 20. Remaining limitations

- **Production deployment UNVERIFIED**: no production rollout, rollback
  rehearsal, pooler-under-load behavior, or Supabase backup/restore has
  been exercised. Disposable-PG evidence does not transfer automatically.
- **Distributed rate limiting not present** (per-process only, §6) and
  **no alert destination configured** (§9) — both need operator
  infrastructure decisions (shared store / webhook endpoint).
- **Metrics scrape wiring** (Prometheus server, dashboards, alert rules on
  the Prometheus side) is operator work; endpoint + auth are ready.
- **No background scheduler** exists; alert evaluation and stale sweeps
  are on-demand super-admin actions (deliberate: no blind financial
  retries).
- **CI workflow not yet executed on GitHub** (`IMPLEMENTED BUT UNVERIFIED`).
- OpenAI/Anthropic remain **NOT CONFIGURED** (optional).

## 21. Manual production configuration required

`LOG_FORMAT`, `RATE_LIMIT_*`, `METRICS_TOKEN`, `ALERT_WEBHOOK_URL`,
`ALERT_*` thresholds, `SECURITY_HSTS_ENABLED` (only behind HTTPS),
explicit `CORS_ORIGINS`, discovered/rotated secrets via secret manager,
Supabase backup plan confirmation + restore rehearsal, Prometheus scrape
configuration, and production price/wallet activation (unchanged from
Step 10 §17). No production settings were changed by this step.

**Completion:** Definition of Done (1)–(15) met at the implementation +
disposable-verification level, with production-only items explicitly
**UNVERIFIED** above: **STEP 11 — COMPLETED** (operational implementation;
not a production-readiness claim).
