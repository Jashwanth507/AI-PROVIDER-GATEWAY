# Deployment Readiness Checklist

> **Current status (2026-12-18): deployed and live.** Website
> https://ai-provider-gateway-xpru.vercel.app (Vercel), API
> https://ai-provider-gateway-1.onrender.com (Render, migrations run at boot),
> database on Supabase. CORS is set for the Vercel origin, Top Billing is the
> active provider and Claude Fable 5 has an active price. End-to-end browser
> results are in the README "Production verification (2026-12-18)" table. The
> checklist below is the earlier pre-hosting review and is kept for history;
> items still open there (alerting destination, Prometheus server, live
> Razorpay, admin MFA, custom domain) remain open.

**Status: NOT production-ready — unverified.** This checklist is separate
from Step 6 (provider adapters), which is formally closed for configured
providers in `docs/live-provider-and-supabase-verification.md` §F. Nothing
here claims production readiness; items that have not been exercised in a
production-like deployment are marked **UNVERIFIED**.

Last reviewed: 2026-12-15 · Alembic head: `8f3d2a5b7c9e` (production remains `d1777fae1e0b`)

| Area | Code / evidence present | Status |
|---|---|---|
| Production environment variables & secret management | Settings load from environment with `backend/.env` fallback; DB credentials assembled via SQLAlchemy `URL.create`; JWT secret has no default (auth fails closed when unset); provider keys read via `SecretStr`. No external secret manager (e.g. vault/KMS/env injection in a hosting platform) has been deployed or verified. | **UNVERIFIED** |
| CORS configuration | `CORSMiddleware` configured from settings; wildcard origins automatically disable credentials (incompatible combination guarded). Production origin list values not yet set/reviewed for a deployed frontend. | **UNVERIFIED** |
| JWT configuration | Access-token auth with DB-backed user/tenant/role resolution; secrets never returned/logged. Token expiry/rotation/key-compromise procedure not yet exercised in production. | **UNVERIFIED** |
| Database connection pool & Supabase pooler behavior | Engine pool settings exist (size 5, overflow 10, timeout 30s, recycle 1800s, `pool_pre_ping`); live app database is behind the Supabase pooler (host observed during read-only audit). Behavior under production load/concurrency through the pooler (including row-lock waits and statement timeouts) has only been verified on loopback disposable PostgreSQL 16.2, and the production DB is PostgreSQL 17.12 via pooler. | **UNVERIFIED** |
| Rate limiting & abuse protection | Implemented (Steps 11–12): fixed-window limits per API key / user / IP plus a stricter auth bucket, `429` with `Retry-After` and `X-RateLimit-*`; shared Redis store when `REDIS_URL` is set (multi-worker verified locally on real Redis 8.12.2), memory fallback documented as per-process; request-body size cap; upstream provider 429s mapped/sanitized. Production Redis instance not yet provisioned. | **UNVERIFIED (production)** |
| Logging & monitoring | `app/core/logging.py` with text or JSON structured logs, request-correlation ids and secret redaction (tested). `/metrics` Prometheus endpoint (token or super-admin auth) with Prometheus configs in `ops/prometheus/` (server not deployed). Log shipping, retention, dashboards and alert routing have not been set up or verified in production. | **UNVERIFIED (production)** |
| Health checks & alerting | `GET /health/live` (liveness), `GET /health/ready` (database/config/circuit components, no secrets) and legacy `GET /health`, `GET /health/db` exist. Alert dispatcher with cooldown, bounded retries and signed-destination shaping (Slack/Discord/Teams/generic) delivers only when `ALERT_WEBHOOK_URL` is configured; verified to a local receiver, no production destination yet. Probe wiring in a production orchestrator is not yet verified. | **UNVERIFIED (production)** |
| Database backup & restore testing | Disposable-PostgreSQL restore drill passed (Step 11) and `scripts/supabase_*` backup → verify → isolated restore → financial-integrity chain verified end-to-end on disposable PG. **Production** backup plan/retention is unconfirmed and no restore rehearsal against a Supabase backup has been done (needs staging project + operator access). | **UNVERIFIED (production)** |
| Deployment & rollback procedures | Local uvicorn runs verified; no production deployment, release process, migration-on-deploy procedure, or rollback has been exercised. Alembic downgrade paths exist in revisions but are untested against production. | **UNVERIFIED** |
| Production billing & pricing controls | Code controls verified on disposable DBs: super-admin-only pricing/wallet endpoints, versioned Decimal pricing, no public top-up, atomic settlement, reconciliation queue/audit. Production currently has **no active developer prices** (verified read-only) and pricing activation, crediting policy, spend limits and billing reconciliation operations are deliberately not yet configured. | **UNVERIFIED** |
| Operational incident & reconciliation procedures | Reconciliation inspect/settle/release/keep-pending endpoints, audit trail and commit-failure recovery are implemented and verified on disposable PostgreSQL (including concurrency). No on-call runbook, escalation path, or production incident drill exists yet. | **UNVERIFIED** |

## Step 11 updates (2026-12-14)

Implemented and disposable/unit-verified in Step 11 (see
`docs/step-11-reliability-monitoring.md`): `/health/live` + `/health/ready`
(component status, no secrets); single-process rate limiting
(key/user/IP/auth buckets, 429 + `Retry-After`, env-configured — **not**
distributed across workers); JSON structured logging with correlation ids
and secret redaction (opt-in via `LOG_FORMAT=json`); `/metrics`
(Prometheus text, token- or super-admin-protected); alerting interface
with cooldown (delivery only when `ALERT_WEBHOOK_URL` is configured —
currently undelivered by design); security headers; operations
overview + audited stale-reservation sweep; psycopg prepared statements
disabled for pooler compatibility; CI workflow YAML (validated locally,
**not yet executed on GitHub**); disposable backup/restore drill passed.

Still **UNVERIFIED** for production: backup/restore of the actual
Supabase database, deployment/rollback execution, pooler behavior under
production load, distributed rate limiting, alert delivery to a real
destination, production CORS/JWT values, and production pricing/wallet
activation. The table above remains accurate where it says UNVERIFIED;
do not treat this update as production readiness.

## Step 12 updates (2026-12-14) — production-readiness closure

Implemented since the Step 11 update (see
`docs/production-readiness-closure.md` for the blocker matrix): Razorpay
payment adapter + top-up orders/webhooks with exactly-once wallet
crediting (mocked-transport sandbox flow verified; **live test-mode
pending merchant keys**); new migration `7c1a9e2b4d6f` (payments tables,
**not applied to production**, reversibility verified on disposable PG);
pricing-readiness report endpoint; optional Redis-backed distributed rate
limiting (single-process memory fallback remains default; failure policy
documented); alert delivery retries; Prometheus scrape/alert-rule configs
(`ops/prometheus/`, YAML-validated, server not yet deployed); strict
production startup validation (JWT strength, DB, CORS wildcard fail
closed) and restricted CORS methods/headers.

Still **UNVERIFIED** for production: live payments (needs merchant
credentials), production backup/restore rehearsal, deployment/rollback
execution, Supabase pooler behavior under load, distributed limiter with a
real Redis, alert delivery to a real destination, Prometheus scraping,
production CORS/JWT values, pricing/wallet activation. Overall:
**IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION PENDING** (not
production-ready yet).

## Final phase update (2026-12-14) — go-live report

See `docs/final-production-go-live-report.md` for the complete blocker
matrix and evidence. Summary: payments (Razorpay adapter + exactly-once
webhooks) implemented and mock-sandbox verified (**live sandbox pending
merchant test keys**); pricing-readiness endpoint added (production:
0/43 models ready — no prices activated); distributed Redis rate limiting
implemented and multi-process-verified locally against a shared store
(**real Redis not configured**); alert delivery verified to a local
receiver (**no production destination**); real Prometheus 3.17 scraped
the staging app successfully (**no monitoring server deployed**);
payments migration `7c1a9e2b4d6f` verified upgrade/downgrade on disposable
PG (**not applied to production**); strict production startup validation
and CORS allowlists added. Production backup/restore, pooler-under-load,
deployment/rollback, domain/HTTPS, and pricing activation remain
**UNVERIFIED / operator-owned** with exact instructions in the go-live
report. Overall: **IMPLEMENTATION COMPLETE — EXTERNAL CONFIGURATION
PENDING**.

## Pre-hosting phase update (2026-12-14)

Top Billing benchmark parity implemented where adapters safely support it:
Responses + Anthropic Messages APIs (real SDKs verified), capability
rejection, spend caps + warnings, IP allowlist, request inspection,
outgoing signed webhooks, model discovery filters. Local staging stack
verified end-to-end (real Redis 8.12.2 across two workers, real
Prometheus scrape, alert delivery to a local receiver, disposable-PG
migration up/down/up for `7c1a9e2b4d6f` + `8f3d2a5b7c9e`). Still pending
external configuration: Razorpay test-mode credentials (genuine sandbox
flow unverified), Supabase staging project + pooler verification,
production backups restore rehearsal, production Redis/alert destination/
Prometheus server, domain/HTTPS, pricing activation, production
migration. Classification: **LOCAL INFRASTRUCTURE VERIFIED — EXTERNAL
SERVICES PENDING**. See `docs/pre-hosting-completion-report.md`.

## Supabase staging update (2026-12-14)

Scripts + runbooks complete and locally verified (`scripts/supabase_*.ps1`
end-to-end on disposable PostgreSQL: check → backup → verify → isolated
restore → financial integrity; migrations up/down/up incl. `7c1a9e2b4d6f`
+ `8f3d2a5b7c9e`). **No Supabase staging project exists or is accessible
from this workspace** (no CLI/token/credentials), so staging-project
creation, real pooler verification, managed-backup confirmation, and
restore-to-new-project remain operator actions with exact steps in
`docs/supabase-staging-completion-report.md`. Production untouched
(revision still `d1777fae1e0b`).

## Three external services update (2026-12-15)

Local staging verification with real Redis 8.12.2 (ACL user, two uvicorn
workers) passed 19/19 checks: shared rate-limit counters across workers
(5 allowed → 429x2), `Retry-After`, `gateway_rate_limit_store_up{backend="redis"} 1`,
wrong-password/unauthenticated rejection, ACL command denial, outage
policy (gateway open / auth closed), restart recovery, alert delivery with
bounded retry + recovery to a **local** receiver, and Razorpay
unconfigured webhook fail-closed (503). Still external: Razorpay
Test-Mode sandbox (no merchant keys), real alert destination URL,
production/managed Redis. See `docs/three-services-completion-report.md`.

## Notes

- Items above are **deployment/operations** concerns; they do not reopen
  Step 6. Provider-adapter architecture for the configured providers
  (Top Billing, Gemini) is closed as documented in
  `docs/live-provider-and-supabase-verification.md` §F.
- OpenAI and Anthropic remain **OPTIONAL — NOT CONFIGURED** and are not
  blockers for the initial Top Billing + Gemini release.
- The optional Supabase future-object default-privilege hardening SQL
  reviewed in the verification report §D remains **not executed**; any
  future SQL execution requires separate explicit approval.
- Any change to the statuses above should cite fresh evidence (command,
  environment, date, result) rather than assumption.
