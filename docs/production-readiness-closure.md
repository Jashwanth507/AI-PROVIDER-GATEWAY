# Production Readiness Closure

**Final classification: IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** ·
Date: 2026-12-14 · Alembic head: `7c1a9e2b4d6f` (payments migration; not yet
applied to production) · Production modified by this work: **none**.

The platform code is complete and regression-verified. What remains is
external configuration and production-only verification that must not (and
cannot) be fabricated from code alone: merchant credentials, a real
distributed store, a notification destination, a monitoring server,
production backups, and a controlled production rollout.

## 1. Original production blockers

Payment integration absent; production backup/restore unverified; deployment
and rollback unverified; Supabase pooler behavior under load unverified;
single-process rate limiting; no alert destination; no Prometheus scraping;
CORS/JWT production values unreviewed; production pricing/wallets inactive.

## 2. Blocker matrix

| # | Problem | Existing implementation | Required change | Risk | Verification method | Production config required | Status |
|---|---|---|---|---|---|---|---|
| B1 | No payment gateway | None (admin credits only) | Razorpay hosted-checkout adapter + orders/webhooks (done in code) | High (money) | Mocked-transport sandbox flow (9 tests); live sandbox needs test keys | Razorpay test+live keys, webhook secret, dashboard webhook URL | **IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** (live sandbox pending credentials) |
| B2 | Backup/restore unverified | Disposable drill (Step 11) | Confirm Supabase backup plan; rehearse prod-backup restore into isolated project | High | Restore drill on disposable (done); prod restore rehearsal (not done) | Supabase backup/PITR plan confirmation | **UNVERIFIED** (operator action) |
| B3 | Deployment/rollback unverified | Local uvicorn runs; documented procedure | Staging deploy + rollback rehearsal | High | Disposable migration up/down/up verified; staging deploy not performed | Hosting platform + domain + TLS | **UNVERIFIED** |
| B4 | Pooler behavior under load | `prepare_threshold=0`, transaction-scoped locking, pool settings | Representative staging load via Supabase pooler (transaction mode) | Medium | Loopback PG16.2 concurrency 11/11; prod pooler is PG17.12 (prior read-only audit) | Staging project behind pooler | **UNVERIFIED** |
| B5 | Single-process rate limiting | In-memory limiter (Step 11) | Redis-backed shared limiter when multi-worker (implemented) | Medium | Shared-store tests (2 limiter instances, one fake Redis; failure policy tests) | Redis instance + `REDIS_URL` | **IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** |
| B6 | No alert destination | Dispatcher + cooldown (Step 11) | Webhook receiver (Slack/email bridge/etc.) | Medium | Mock-transport delivery + retry tests pass; no real destination | `ALERT_WEBHOOK_URL` pointing at operator receiver | **NOT CONFIGURED** |
| B7 | No Prometheus scraping | `/metrics` endpoint (Step 11) | Prometheus server + scrape config (provided in `ops/prometheus/`) | Low | YAML validated; endpoint tests pass | Monitoring host + `METRICS_TOKEN` file | **IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** |
| B8 | CORS/JWT prod values | Code protections (wildcard+credentials guard, JWT fail-closed, alg allowlist, exp required) | Set explicit origins; strong JWT secret (≥32 chars enforced at prod startup) | Medium | Unit tests (validation, startup fail-closed in prod) | Frontend origin list; secret rotation procedure | **IMPLEMENTED BUT UNVERIFIED** (values are operator-set) |
| B9 | No production pricing/wallets | Versioned pricing + readiness report (this phase) | Operator-approved price activation + wallet funding procedure | High (money) | Readiness endpoint tested; activation deliberately not performed | Approved price sheet; admin activation ceremony | **BLOCKED — APPROVAL REQUIRED** |
| B10 | CI not yet run on GitHub | Workflow file (Step 11, YAML-validated) | First GitHub Actions run | Low | Local suite 373 green; Actions pending first push | Repository remote | **IMPLEMENTED BUT UNVERIFIED** |

## 3. Payment provider architecture

**Provider: Razorpay** (INR-native, hosted checkout, test mode, signed
webhooks; matches the INR-only wallet era). No payment code existed before;
no provider was previously selected in the codebase. Integration is a thin
REST adapter (`app/payments/razorpay.py`, no SDK dependency) behind a
provider-agnostic protocol (`app/payments/base.py`); another provider can
be added by implementing the protocol and swapping
`app/payments/dependencies.py:get_payment_adapter`.

- **Order creation**: `POST /v1/orders` (Basic auth), amount in paise,
  unique `receipt` (provider-side idempotency), notes carry tenant id.
- **Checkout**: hosted Razorpay Checkout using the public `key_id` +
  `provider_order_id` returned by `POST /v1/wallet/topups` (JWT-authenticated
  own-tenant endpoint). No card data touches this server.
- **Webhooks**: `POST /v1/payments/webhook/razorpay` verifies
  `X-Razorpay-Signature` = HMAC-SHA256(raw body, webhook secret) with
  constant-time comparison, deduplicates by `x-razorpay-event-id`
  (unique row), and **re-fetches the payment from Razorpay** before
  crediting (status must be `captured`, amount/currency/order must match
  the stored order). Failed/authorized/refund events are recorded without
  crediting; refunds never auto-debit the wallet (audited admin decision).
- Storage: `payments` + `payment_webhook_events` (migration
  `7c1a9e2b4d6f`, reversible, verified upgrade→downgrade→upgrade on
  disposable PostgreSQL). Amounts are integer minor units + currency.
- Configuration (env/secrets manager only): `RAZORPAY_KEY_ID`,
  `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`,
  `PAYMENT_MIN_AMOUNT`, `PAYMENT_MAX_AMOUNT`. Dashboard: enable Payment
  webhooks (`payment.captured`, `payment.failed`, `payment.authorized`,
  `refund.processed`) to the public HTTPS webhook URL (ports 80/443,
  Razorpay IP ranges allowed through firewall).

## 4. Payment sandbox verification

Automated sandbox-equivalent flow **VERIFIED** with a mocked Razorpay
transport (9 tests): order creation → signed `payment.captured` webhook →
exactly-once wallet credit (₹100, ledger `credit:payment:{order_id}`) →
duplicate webhook deduped → invalid signature 400 → amount/currency
mismatch rejected → failed-then-captured retry credits once → refund
recorded without clawback → unconfigured → 503 → tenant-scoped history.
End-to-end test additionally proves chat settlement + analytics after
top-up. **Live Razorpay test-mode verification: BLOCKED — APPROVAL
REQUIRED** (needs test-mode merchant keys configured by the operator;
never paste secrets into chat/source). Do not claim live sandbox success
until test-mode keys are configured by the operator and the flow is run
against `api.razorpay.com` test mode.

## 5. Wallet crediting safety

Credit path: webhook signature → event dedup → order row lock → amount/
currency/order match → provider re-fetch (`captured`) → wallet credit
(`commit=False`) + order `paid` transition in **one transaction**.
Idempotency is triple-layered (event-id unique, order status guard,
wallet idempotency key). Client success callbacks are never consulted.
No card numbers/CVVs are received or stored (hosted checkout only).

## 6. Pricing activation procedure (operator-controlled)

1. Agree developer prices + provider-cost rates per model (documented
   sheet; never invented by the platform).
2. Configure via `POST /admin/pricing` (super-admin; currency must match
   wallet currency — enforced fail-closed at request time).
3. Verify with `GET /admin/pricing/readiness` (per-model: price present,
   currency vs wallets, provider costs, provider credentials).
4. Smoke-test on a disposable/staging tenant with a tiny request; check
   reservation/settlement/analytics.
5. Activate production traffic gradually. **No automatic activation exists
   or was performed**; production currently has no active prices.

## 7. Redis & distributed rate limiting

`REDIS_URL` selects the shared store (atomic `INCR`+`EXPIRE` fixed
windows, hashed identities, wallet-independent). Failure policy
(`RATE_LIMIT_STORE_FAILURE_POLICY`): `open` degrades gateway traffic but
auth endpoints always fail closed; `closed` rejects all. Store health is
exported on `/metrics`. Tests: shared-store enforcement across two limiter
instances against one fake Redis, failure-policy HTTP behavior, exact
concurrent counting. Without `REDIS_URL` the per-process limiter remains
active and the limitation is documented in code, metrics and here.
**VERIFIED** (fake-Redis unit/integration); real Redis instance is
operator configuration.

## 8. Alert destination configuration

Dispatcher now retries delivery (bounded, `ALERT_DELIVERY_ATTEMPTS`
default 2, max 3) against `ALERT_WEBHOOK_URL` and reports
`delivered/attempts/destination_configured` honestly. Point it at any
receiver (Slack/email bridge/PagerDuty-style webhook). Test with
`POST /admin/alerts/test`. No destination is configured today:
**NOT CONFIGURED**.

## 9. Prometheus integration

`ops/prometheus/prometheus.yml` (15s scrape, token-file auth) and
`ops/prometheus/alert.rules.yml` (down, DB down, backlog, breaker open,
rate-limit store down, pool exhaustion risk, high error rate) are provided
and YAML-validated. `/metrics` additionally exports rate-limit rejections
by dimension and store health. No Prometheus server is deployed yet:
**IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING**. Dashboard
JSON is intentionally not bundled (import the standard FastAPI/Prometheus
dashboards against these metric names).

## 10. Supabase pooler verification

Code-side compatibility is verified (prepared statements disabled,
transaction-scoped locks only, no session state — grep-audited).
Representative verification remains **UNVERIFIED**: loopback PG 16.2
concurrency (11/11) does not prove behavior through the Supabase
transaction pooler (PG 17.12) under load. Required: staging project
behind the pooler in transaction mode + the concurrency suite pointed at
it (`WALLET_TEST_DATABASE_URL`) + a small concurrent-load smoke. No
production load testing was or will be performed without approval.

## 11. Backup and restore evidence

Disposable drill (Step 11): pg_dump → restore → ledger consistency
**VERIFIED**. Production: **UNVERIFIED** — confirm the Supabase backup/PITR
plan, retention and owners in the dashboard; rehearse restoring a
production backup into an isolated project; verify wallet/ledger/
settlement/request/usage consistency (queries in Step 11 doc §13) before
relying on it. Never restore over production.

## 12. CORS & JWT verification

CORS: wildcard+credentials guard retained; methods/headers restricted to
explicit allowlists (GET/POST/PATCH/DELETE/OPTIONS;
Authorization/Content-Type/Idempotency-Key); production validation warns on
`*` origins and startup fails closed for it in production. JWT: HS256-family allowlist only,
`exp`+`iat` required, type-checked, DB-backed roles; no iss/aud claims
(documented limitation); rotation = new secret + restart (invalidate all
tokens). Production values: **operator to set/verify**.

## 13. HTTPS & security verification

HSTS opt-in (`SECURITY_HSTS_ENABLED` + HTTPS), Step 11 security headers,
Bearer-token auth (no cookies → cookie flags N/A). Webhooks must be
served over HTTPS on 80/443 with Razorpay source IPs allowed. Domain/TLS
are hosting-platform concerns: **UNVERIFIED** until provisioned. No
security regression: RLS/grants untouched, optional hardening SQL still
unexecuted (`BLOCKED — APPROVAL REQUIRED`).

## 14. Deployment procedure

See `docs/step-11-reliability-monitoring.md` §14 + §17 of this task's
implementation: env/secrets → backup → `alembic upgrade head` (now
`7c1a9e2b4d6f`) in maintenance window → start → `/health/live` +
`/health/ready` → smoke (models list, tiny funded test-tenant request —
paid-call approval required) → watch `/metrics` + operations overview.
Migration safety verified on disposable: empty→head, downgrade −1 (payments
tables dropped, finances untouched), upgrade→head. Note: the pre-existing
hardening migration assumes Supabase roles exist (fails on vanilla PG
without them — create `anon/authenticated/service_role` roles first on
non-Supabase targets).

## 15. Rollback procedure

Stop new version → `alembic downgrade -1` (payments tables) only with a
pre-migration backup and only where no payments were processed against the
new schema (otherwise roll code back only and keep schema) → restart
previous image → readiness + operations checks. **UNVERIFIED** in staging;
rehearse before first production migration.

## 16. Load-test results

No load testing was performed against production. Disposable evidence:
concurrency suites (11 PG tests, multi-connection), rate-limit concurrent
exactness, pool-exhaustion timeout, full suite 373 passed on PG 16.2
loopback. Production-scale load/pooler testing: **UNVERIFIED**.

## 17. Security findings

No new production security defects found. Residual items: optional
`supabase_admin` future-object default-privilege hardening (reviewed,
unexecuted, approval required); JWT iss/aud absent (short-lived DB-backed
tokens mitigate); CORS wildcard must never reach production (now
startup-blocking there).

## 18. Production configuration required

Razorpay test+live keys and webhook secret; dashboard webhook URL;
`REDIS_URL` (+ auth/TLS) if multi-worker; `ALERT_WEBHOOK_URL` receiver;
`METRICS_TOKEN` + Prometheus host; explicit `CORS_ORIGINS`; strong
`JWT_SECRET` (≥32 chars) via secret manager; `LOG_FORMAT=json` recommended;
`SECURITY_HSTS_ENABLED=true` behind HTTPS; Supabase backup plan
confirmation; approved price sheet + initial wallet funding procedure.

## 19. Operator actions pending

1. Create Razorpay merchant account; supply test keys via env/secrets
   manager; run live test-mode flow; then live keys + webhook config.
2. Decide deployment topology (workers/instances) → provision Redis if >1.
3. Provision alert receiver + Prometheus server; apply `ops/prometheus/`.
4. Confirm Supabase backups/PITR; rehearse restore into isolated project.
5. Provision staging behind the Supabase pooler; run concurrency suite +
   load smoke against it.
6. Set production CORS/JWT/domain/TLS; rehearse deployment + rollback in
   staging; approve production migration `7c1a9e2b4d6f`.
7. Approve price sheet; activate via `/admin/pricing` + readiness report;
   fund test tenant; controlled launch.

## 20. Final readiness assessment

**IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING.**

All code-level blockers from Steps 6–11 are resolved and regression-verified
(373 passed incl. PG concurrency, migration reversibility, payment sandbox
flow with mocked transport, distributed-limiting code path, alert delivery
retries, strict production startup validation). Production readiness itself
remains **UNVERIFIED** until the operator actions in §19 are completed —
in particular live payment verification, production backup/restore,
pooler-under-load, and a staging deployment/rollback rehearsal. Nothing in
this document should be read as "production ready" yet.
