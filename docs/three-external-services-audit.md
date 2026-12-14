# Three External Services — Integration Audit (Phase 1)

Date: 2026-12-14 · Scope: Razorpay / Redis / Alert Webhook. Presence-only
config inspection (no secret values read into reports). Companion:
`docs/three-services-completion-report.md`.

## 1. Features already implemented (reused, not rebuilt)

| Service | Implementation | Key files |
|---|---|---|
| Razorpay | REST adapter (no SDK dep): `POST /v1/orders`, Basic auth, unique `receipt`; webhook HMAC-SHA256 (constant-time `hmac.compare_digest`) over raw body; `x-razorpay-event-id` dedup; provider re-fetch (`fetch_payment`) before crediting; amount/currency/tenant verified in `services/payments.py`; wallet credited exactly once via `wallet_service.credit` inside the order-transition transaction; refunds recorded without automatic clawback. Mocked-transport tests: 9 passing. | `backend/app/payments/razorpay.py`, `backend/app/payments/base.py`, `backend/app/services/payments.py`, `backend/app/api/routes/payments.py` (`POST /v1/wallet/topups`, `GET /v1/wallet/topups`, `POST /v1/payments/webhook/razorpay`, admin list) |
| Redis limiting | Async Redis fixed-window limiter (`INCR` + `EXPIRE` on first hit, key `rl:{dimension}:{sha256-identity-hash}:{window}`), selected only when `REDIS_URL` set; otherwise documented per-process memory limiter. Failure policy: auth routes fail closed (429); other paths degrade open unless `RATE_LIMIT_STORE_FAILURE_POLICY=closed`. Metrics: `gateway_rate_limit_store_up{backend="redis"\|"memory"}`, failures counter, rejections per dimension. | `backend/app/core/rate_limit.py`, `backend/app/core/middleware.py` (429 + `Retry-After`, `X-RateLimit-*`), `backend/app/services/metrics.py` |
| Alert webhook | Dispatcher with per-alert cooldown, bounded retries (default attempts 2, capped 3, 0.2s×attempt backoff, 5s timeout), honest `delivered=False` when unconfigured; payload sanitized (no secrets/tenant ids/amounts). This phase added receiver shaping: Slack/Teams (`text`), Discord (`content`/`embeds`), others generic JSON. Test endpoint `POST /admin/alerts/test` (super-admin) + evaluator rules (reconciliation backlog, stale reservations, failed tx, low balance, open circuits). | `backend/app/services/alerting.py`, `backend/app/api/routes/operations.py` |

## 2. Features enabled at runtime in this environment (before this phase)

| Service | Enabled? | Evidence (presence-only, 2026-12-14) |
|---|---|---|
| Razorpay | **No** | `RAZORPAY_KEY_ID/SECRET/WEBHOOK_SECRET` unset in `backend/.env`, process env, and (absent) `backend/.env.staging`. Startup warning: "Razorpay payments are not configured". Top-up/webhook endpoints return 503 `payment_not_configured` (verified live in staging driver). |
| Redis | **No** | `REDIS_URL` unset everywhere → memory limiter (single-process). `gateway_rate_limit_store_up{backend="memory"}`. |
| Alert webhook | **No** | `ALERT_WEBHOOK_URL` unset → alerts logged only, `delivered=False`. |

Exact env var names the app expects (from `app/core/config.py`):
`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`,
`PAYMENT_MIN_AMOUNT`, `PAYMENT_MAX_AMOUNT`, `REDIS_URL`,
`RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_PER_KEY_PER_MINUTE`,
`RATE_LIMIT_PER_USER_PER_MINUTE`, `RATE_LIMIT_PER_IP_PER_MINUTE`,
`RATE_LIMIT_AUTH_PER_MINUTE`, `RATE_LIMIT_STORE_FAILURE_POLICY=open|closed`,
`ALERT_WEBHOOK_URL`, `ALERT_DELIVERY_ATTEMPTS`, `ALERT_COOLDOWN_SECONDS`,
`ALERT_RECONCILIATION_BACKLOG_THRESHOLD`, `ALERT_STALE_RESERVATION_MINUTES`,
`METRICS_TOKEN`.

Important loading fact: the app reads `backend/.env` + process environment
only. It does **not** auto-read `backend/.env.staging`. Staging values must
be injected into the process env (launcher scripts do this) or merged into
the provider secret store. `scripts/three_services_check.ps1` implements
that loading for checks.

## 3. Missing environment variables / external credentials required

- **Razorpay Test Mode**: test `key_id` (`rzp_test_…`), test key secret,
  separate webhook secret, and an HTTPS staging domain for the webhook URL.
  None exist here; no merchant account access. Tunnel tools
  (ngrok/cloudflared) and Docker are **absent** on this machine
  (`where.exe` checks), so a genuine sandbox webhook cannot be received
  in this environment. → externally blocked (exact dashboard steps in the
  completion report).
- **Alert destination**: a real Slack/Discord/Teams (or generic HTTPS)
  incoming-webhook URL created by the operator in their workspace. None
  exists here. → externally blocked for *external* delivery; local-receiver
  delivery is verified in staging and is **not** claimed as external.
- **Redis**: no pre-existing server/config in this environment. A real
  Redis 8.12.2 binary was previously downloaded/verified (publisher
  SHA-256 matched) and reused locally for staging; production/managed
  Redis remains operator-provisioned (TLS `rediss://`, auth, private
  network).

## 4. Available local services

- Real Redis 8.12.2 (Windows msys2 build, loopback) — staged this phase.
- Disposable PostgreSQL 16.2 (pgserver) for staging DB — separate from
  production Supabase (untouched).
- `compose.prehosting.yml` defines redis:8-alpine + app + prometheus for
  Docker hosts; Docker is absent here, so the Compose stack itself is
  config-validated but **not executed** in this environment.
- Local alert receiver (loopback HTTP) for dispatcher verification only.

## 5. Exact configuration steps (summary; detail in completion report)

1. Razorpay Dashboard (Test Mode) → API Keys → generate test pair →
   Webhooks → add `https://<staging-domain>/v1/payments/webhook/razorpay`
   (events: payment.captured/failed/authorized, refund.processed) with a
   webhook secret → put values in `backend/.env.staging` (gitignored) /
   secret manager → run `scripts/three_services_check.ps1`.
2. Redis: provision authenticated Redis (compose `redis` service or
   managed `rediss://`), restricted app user (`~rl:*`, +ping/incr/expire),
   set `REDIS_URL`, restart app, confirm
   `gateway_rate_limit_store_up{backend="redis"} == 1`.
3. Alerts: create incoming webhook in Slack/Discord/Teams → set
   `ALERT_WEBHOOK_URL` → `POST /admin/alerts/test` must return
   `delivered=true`.

## 6. Tests required / performed

- Unit/mocked: payments (9), alert dispatch/retry/cooldown + new
  Slack/Discord shaping test, rate-limit middleware (in `test_reliability.py`).
- Staging (this phase): two uvicorn workers + real Redis (ACL user) +
  disposable PG: shared counter across workers (429 after limit),
  `Retry-After`, metrics `backend="redis"`, wrong-password/unauthenticated
  rejection, ACL denies FLUSHALL, outage policy (gateway open / auth
  closed), restart recovery, alert delivery to local receiver incl.
  bounded-retry failure and recovery, Razorpay-unconfigured 503.
  Evidence numbers: see completion report (filled from executed driver).
- Not performed (blocked): live Razorpay test-mode checkout/webhook,
  external alert delivery, Compose/Docker execution.

## 7. Security notes

No secrets printed/logged; staging scripts refuse production-host matches;
Redis staging is loopback-only with auth + ACL; alert payloads contain no
secrets/amounts/tenant ids; wallet crediting never trusts redirects or
unverified webhooks; no production config/data/schema touched; no Live
Mode keys used.
