# Pre-Hosting Operator Guide

Exact manual steps for every item that needs an account/dashboard outside
this workspace. Never paste secrets into chat, git, or docs — use your
secret manager / gitignored env files only.

## 1. Supabase staging project

1. supabase.com → New project → name `gateway-staging`, region near prod.
2. Dashboard → Connect → **Transaction pooler** (port 6543): copy host,
   user (`postgres.<project-ref>`), and set the database password.
3. `.env.staging`: `DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD/DB_SSLMODE=require`
   from that dialog (template: `.env.staging.example`).
4. Verify: `alembic current` (run from `backend/` with staging env
   exported), then `alembic upgrade head`, then run
   `WALLET_TEST_DATABASE_URL=<staging-pooler-url> pytest tests/integration/test_wallet_concurrency.py -m integration -q`.
   Note: do NOT point destructive tests at production.
5. Backups: Dashboard → Database → Backups — record schedule/retention/
   PITR; restore latest backup into a **new isolated project** and run
   ledger-consistency queries (wallet balance = Σcredits − Σsettlements
   −Σdebits per wallet; counts by billing status).

## 2. Razorpay TEST mode (do not use live keys here)

1. Dashboard (test mode toggle ON) → Settings → API Keys → generate
   test key pair (`rzp_test_…`). Settings → Webhooks → add URL
   `https://<staging-domain>/v1/payments/webhook/razorpay` (must be
   HTTPS, port 443; Razorpay blacklists localhost/tunnel domains in
   production mode — use a real staging domain) with events
   `payment.captured`, `payment.failed`, `payment.authorized`,
   `refund.processed`; copy the webhook secret.
2. Env (secret manager/local `.env.staging`): `RAZORPAY_KEY_ID`,
   `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`.
3. Flow: login → `POST /v1/wallet/topups {amount}` → open Checkout with
   returned `key_id` + `provider_order_id` → pay with test card
   `4111 1111 1111 1111` → webhook arrives → balance increases **once**;
   replay the same webhook from Dashboard → Webhooks → logs → balance
   unchanged. Failed payment: use a failing test card/method until
   `payment.failed` arrives; wallet must stay unchanged.
4. Only after test-mode passes: repeat with live keys under separate
   approval. Never credit from the checkout redirect.

## 3. Redis (managed or self-hosted)

1. Provision Redis 7+/8 (managed: e.g. Redis Cloud/Upstash/ElastiCache,
   or your VPS package manager `redis-server`).
2. Enable auth (`requirepass` / ACL user), TLS (`rediss://`) where the
   provider supports it, bind private network only.
3. Set `REDIS_URL=redis://:<password>@<host>:6379/0` (or `rediss://…`)
   in the secret manager; restart app; confirm `/metrics`
   `gateway_rate_limit_store_up{backend="redis"} == 1` and run the
   two-worker check from `docs/final-production-go-live-report.md` §12.

## 4. Alert destination

Point `ALERT_WEBHOOK_URL` at any HTTPS receiver (Slack incoming webhook,
email bridge, PagerDuty-style endpoint). `POST /admin/alerts/test`
(super-admin) must return `delivered=true`; duplicate suppression and
retries are built in (`ALERT_COOLDOWN_SECONDS`, `ALERT_DELIVERY_ATTEMPTS`).

## 5. Prometheus

Install Prometheus (or use managed Grafana Cloud-compatible endpoint):
copy `ops/prometheus/prometheus.yml`, adjust target host, create token
file (`/etc/prometheus/secrets/metrics_token`, mode 0600, contents =
the app's `METRICS_TOKEN`), load `alert.rules.yml`, confirm target UP.

## 6. Domain / HTTPS / CORS / JWT

1. DNS: `api.<domain>` → hosting ingress; TLS cert via host's automation.
2. `CORS_ORIGINS=https://<frontend-domain>` (never `*` in production —
   startup now fails closed on it), `SECURITY_HSTS_ENABLED=true`.
3. `JWT_SECRET`: generate ≥32 random chars
   (`python -c "import secrets; print(secrets.token_urlsafe(64))"`) into
   the secret manager. Rotation = replace + restart (invalidates tokens).

## 7. Pricing activation (separate approval)

Agree the price sheet → `POST /admin/pricing` per model → verify
`GET /admin/pricing/readiness` shows `ready` → smoke test on a staging
tenant → fund production wallets only via audited admin credits or
verified Razorpay payments.

## 8. Production migration (separate approval)

Backup verified (§5) → staging verified (§2–4) → explicit approval →
maintenance window: `alembic upgrade head` → `alembic current` must read
`8f3d2a5b7c9e (head)` → smoke top-up + one tiny authorized request.

## 9. Local pre-hosting stack (no Docker required)

`scripts/prehosting_verify.ps1` runs the targeted test subset.
`scripts/prehosting_up.ps1` requires Docker; without Docker use the
documented local-process staging (disposable PG + binaries) described in
`docs/final-production-go-live-report.md` §12 — two workers, shared Redis,
alert receiver, Prometheus binary.
