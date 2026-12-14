# Final Production Go-Live Report

**Final classification: IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** ·
Date: 2026-12-14 · Alembic local head: `7c1a9e2b4d6f` · Production revision:
`d1777fae1e0b` (**payments migration NOT applied to production — blocked
pending operator approval**) · Production data modified: **none** ·
Real payments / paid provider calls: **none**.

Legend per requirement: **Implemented** · **Configured** ·
**Automated-test verified** · **Sandbox verified** · **Staging verified** ·
**Production verified** · **Blocked by missing external access** ·
**Requires explicit approval**.

## 1. Razorpay sandbox verification evidence

- **Implemented + automated-test verified** (mocked transport): order
  creation, signed-webhook crediting exactly once, duplicate dedup,
  amount/currency mismatch rejection, failed→captured retry, refund
  recording without clawback, unconfigured fail-closed, tenant-scoped
  history, full top-up→chat→analytics e2e — 9 tests in
  `tests/test_payments.py`, all passing.
- **Live sandbox: BLOCKED — missing merchant credentials.** No Razorpay
  test keys exist in this environment (`RAZORPAY_KEY_ID/SECRET/
  WEBHOOK_SECRET` all unset — presence-checked only, values never read
  into logs). A mocked test is not claimed as sandbox verification.
- **Operator procedure to unblock** (Dashboard → Settings → API Keys →
  generate **test-mode** keys; set env `RAZORPAY_KEY_ID=rzp_test_…`,
  `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`; Settings → Webhooks →
  add `https://<staging-domain>/v1/payments/webhook/razorpay` (test mode
  URL, events `payment.captured`, `payment.failed`, `payment.authorized`,
  `refund.processed`; webhook URLs require ports 80/443 and Razorpay IP
  ranges allowed); complete a test payment with Razorpay test card
  `4111 1111 1111 1111`; verify one `credit:payment:{order}` ledger row;
  replay the webhook from the dashboard and confirm no second credit).

## 2. Live payment configuration status

**NOT CONFIGURED** (no merchant account credentials in environment).
Live-mode activation, real transactions, production webhook, and
settlement configuration: **BLOCKED — APPROVAL REQUIRED** (merchant
onboarding completed by operator; enable live keys only after sandbox
verification; never credit from client callbacks — enforced by design).

## 3. Redis connectivity and multi-worker test

- **Implemented + staging-verified locally**: `REDIS_URL` selects the
  shared-store limiter; two real uvicorn worker processes shared one
  Redis-protocol server over TCP and enforced a **combined** limit
  (5×200 then 429 across both workers). Identity hashing, failure policy
  (open degrade, auth fail-closed), and store metrics verified.
- The shared store used for staging verification was a minimal RESP test
  double, **not** a production Redis. **Production Redis: NOT CONFIGURED**
  — provision any Redis-compatible service (managed or self-hosted),
  set `REDIS_URL` (with auth/TLS as applicable) in the secret manager,
  and re-run the two-worker check. Until then, rate limiting is
  per-process (documented in code, metrics `backend="memory"`).

## 4. Alert delivery evidence

- **Implemented + locally verified**: two-process staging delivered a real
  HTTP test alert to a local receiver (`delivered=true, attempts=1`),
  cooldown/retry behavior unit-tested with mocked transport.
- **Production destination: NOT CONFIGURED.** Set `ALERT_WEBHOOK_URL` to
  the operator's receiver (Slack/email bridge/etc.), then
  `POST /admin/alerts/test` must show `delivered=true` before claiming
  delivery. No notification has been claimed without a destination.

## 5. Prometheus scrape evidence

- **Implemented + locally verified with a real Prometheus 3.17.0 binary**:
  scrape config (`ops/prometheus/prometheus.yml`, token file auth) against
  the staging app — target health `up`, `gateway_db_up == 1` queried
  successfully; `alert.rules.yml` loads (YAML-validated).
- **Production monitoring server: NOT CONFIGURED.** Deploy Prometheus
  with the provided configs (credentials file 0600, not in git), confirm
  target `up` in the UI, and import dashboards against the documented
  metric names. `/metrics` without auth returns 401 (verified).

## 6. Supabase backup and restore evidence

- Disposable drill **VERIFIED** (Step 11): pg_dump → restore → wallet/
  ledger consistency on PG 16.2.
- Production server settings observed read-only: PostgreSQL **17.12**,
  `wal_level=logical`, `archive_mode=on` (PITR-capable configuration
  present at server level). **Backup schedule/retention/ownership and any
  restore from a real production backup: UNVERIFIED.**
- **Operator action**: Supabase Dashboard → Database → Backups: confirm
  plan, frequency, retention, PITR window; rehearse restoring the latest
  backup into an **isolated** project/database; verify counts +
  ledger-vs-wallet consistency + alembic revision; record timestamps.
  Never restore over production.

## 7. Transaction-pooler load-test results

- Disposable PG 16.2 multi-connection concurrency **VERIFIED** (11 tests:
  competing reservations, duplicate settlement, settle-vs-release,
  credits, rollback, isolation — final balances match ledger).
- Code-level pooler compatibility: `prepare_threshold=0`, transaction-
  scoped locks only, no session-level state (grep-audited).
- **Real Supabase transaction-pooler behavior: UNVERIFIED.** Required:
  staging project behind the pooler (transaction mode, port 6543-style
  URL) + concurrency suite + small concurrent-load smoke against it.
  No load was run against production.

## 8. CORS and JWT validation

- CORS: explicit methods/headers allowlists in code; wildcard+credentials
  guard; production startup **fails closed** on wildcard origins, missing
  DB, or missing/short (<32 chars) JWT secret (unit-tested paths).
  Production origins: **operator to set** (`CORS_ORIGINS` with the real
  frontend origin; verify allowed/denied preflights in staging).
- JWT: HS256-family allowlist, `exp`/`iat` required, token-type checked,
  DB-backed roles; no iss/aud claims (documented limitation, short-lived
  tokens mitigate). Expired/invalid tokens rejected (existing auth tests).
  Secret rotation = set new `JWT_SECRET` + restart (invalidates all
  tokens) — operator procedure, **not performed**.

## 9. Domain and HTTPS verification

**UNVERIFIED — no production domain/hosting is configured in this
workspace** (no deployment manifests, DNS, or certificates found; only
localhost origins in settings). Operator must provision domain + TLS,
point the API domain at the service, enable
`SECURITY_HSTS_ENABLED=true` behind HTTPS, serve webhooks over HTTPS
(80/443), and verify `/health/live` + `/health/ready` through the public
URL. Nothing was claimed from local settings.

## 10. Pricing activation readiness

Read-only production snapshot (2026-12-14): 43 active catalogue models,
**0 ready** — every model blocked on `no_active_developer_price` (no
production prices exist); wallet currency INR verified. Activation
procedure (no prices were invented or activated): agree price sheet →
`POST /admin/pricing` per model (super-admin) → verify
`GET /admin/pricing/readiness` shows `ready` → staging smoke →
production wallet funding via audited admin credits → gradual launch.
**BLOCKED — APPROVAL REQUIRED** (price sheet + operator activation).

## 11. Migration state

Local head `7c1a9e2b4d6f`; production `d1777fae1e0b`. Migration verified
on disposable PostgreSQL: empty→head (14 tables), downgrade −1 (payments
tables dropped), upgrade→head. Note: the pre-existing hardening migration
requires Supabase roles (`anon/authenticated/service_role`) — create them
first on vanilla PostgreSQL targets. **Production application: BLOCKED —
APPROVAL REQUIRED** (backup verified + staging verified + explicit
approval per §19).

## 12. Staging deployment result

Local staging stack **VERIFIED** (disposable PG 16.2 + two uvicorn
workers + shared rate-limit store + alert receiver + real Prometheus):
health live/ready 200 on both workers; admin login; alert delivered to
receiver; metrics token auth (401 unauthenticated); shared limiting
(5×200 → 429 across workers); insufficient-balance 402 with zero
settlements; top-up 503 (unconfigured, fail-closed); JSON logs with
request correlation; Prometheus target `up`, `gateway_db_up=1`.
A hosted staging deployment (public URL) remains **UNVERIFIED**.

## 13. Rollback result

Migration downgrade/upgrade rehearsed on disposable PostgreSQL (§11).
Application rollback procedure documented in Step 11 §14. Hosted
deployment rollback: **UNVERIFIED** until a staging host exists.

## 14. Full end-to-end regression results

Python 3.12 venv, disposable PG 16.2 configured: **373 passed, 0 failed,
4 skipped, 1 warning** (concurrency 11/11 and pool-exhaustion included;
skips = 2 live opt-ins + 2 Supabase opt-ins). Staging e2e (§12) passed
12/12 checks. No paid provider calls in this phase (insufficient-balance
path rejected before provider invocation).

## 15. Outstanding operator actions

1. Razorpay: create/activate merchant account; test keys → sandbox flow
   (§1) → live keys + production webhook (separate approval for live).
2. Provision Redis (if multi-worker) and set `REDIS_URL`; re-run
   two-worker check against it.
3. Set `ALERT_WEBHOOK_URL` to a real receiver; confirm `delivered=true`.
4. Deploy Prometheus with `ops/prometheus/` configs + token file; confirm
   target `up`; wire alertmanager if desired.
5. Supabase dashboard: confirm backup/PITR plan; isolated restore
   rehearsal with consistency checks.
6. Staging Supabase project behind transaction pooler: concurrency suite
   + small load smoke (`WALLET_TEST_DATABASE_URL`).
7. Provision domain/TLS/hosting; set production `CORS_ORIGINS`, JWT
   secret (≥32 chars) via secret manager; enable HSTS behind HTTPS.
8. Approve price sheet; activate prices via admin API + readiness report;
   fund wallets via audited credits (or live payments after step 1).
9. Approve and apply production migration `7c1a9e2b4d6f` (backup first);
   verify payments endpoints.
10. Rehearse staging deploy + rollback on the real host; then controlled
    production launch with explicit approval.

## 16. Exact commands / dashboard instructions for blocked items

- Razorpay keys: Dashboard → Settings → API Keys (test mode first).
  Webhook: Dashboard → Settings → Webhooks → URL
  `https://<domain>/v1/payments/webhook/razorpay`, secret →
  `RAZORPAY_WEBHOOK_SECRET`. Test card `4111 1111 1111 1111`.
- Redis: provision instance → `REDIS_URL=redis://:<password>@<host>:6379/0`
  (or rediss:// for TLS) in secret manager → restart app → repeat the
  two-worker check (staging script pattern in this report §12).
- Alerts: any HTTPS receiver → `ALERT_WEBHOOK_URL=<url>` →
  `POST /admin/alerts/test` (super-admin) expect `delivered=true`.
- Prometheus: install server → copy `ops/prometheus/prometheus.yml`
  (fix target host) → token file → `promtool check config` → confirm
  Status → Targets = UP.
- Backups: Supabase Dashboard → Database → Backups (confirm schedule/
  retention/PITR) → Restore to a new isolated project → run consistency
  queries from Step 11 §13.
- Pooler staging: create staging project → connect app via its
  transaction-pooler URL → run
  `WALLET_TEST_DATABASE_URL=<staging-url> pytest tests/integration/test_wallet_concurrency.py -m integration`.
- Migration (after approval): backup → `alembic upgrade head` →
  `alembic current` must show `7c1a9e2b4d6f (head)` → smoke top-up 503→
  create with test keys.

## Final classification

**IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING**

All code is implemented and regression/staging-verified locally. Every
remaining item is external (credentials, infrastructure, production data
or schema changes) and gated on operator access/approval as listed above.
This platform is **not** claimed production-ready until §15 items are
executed and evidenced in the actual production environment.
