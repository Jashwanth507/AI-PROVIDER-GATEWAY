# Pre-Hosting Audit (Phase 1)

Date: 2026-12-14 · Scope: repository + environment presence checks only
(no secret values read or printed; production DB touched read-only in the
prior phase snapshot, not re-queried for writes).

## Checklist matrix

| Area | Already implemented | Already configured (this env) | Missing configuration | External account required | Local test available | Staging test available | Requires manual action | Production-only |
|---|---|---|---|---|---|---|---|---|
| Supabase (prod) | App DB via pooler env (`database_configured=true`), migration head local `8f3d2a5b7c9e`, prod revision `d1777fae1e0b` (read-only check) | Production project only; **no staging project, no CLI, no access token** | Supabase staging project not created (no authenticated access) | **Yes — operator creates staging project in dashboard** | Disposable PG 16.2 (pgserver) | Local staging stack (below) | Create staging project; copy pooler URL into `.env.staging` | **Yes** |
| Alembic | 9 revisions incl. payments + spend-cap/webhook; upgrade/downgrade verified on disposable PG (roles pre-created for hardening migration) | Local head `8f3d2a5b7c9e` | — | No | Yes (disposable) | Partial (local staging DB) | Approve + apply to prod later | **Yes** |
| Razorpay | Adapter + orders/webhooks + exactly-once crediting | **No keys** (`RAZORPAY_*` unset) | Test keys, webhook secret, dashboard webhook URL | **Yes — merchant account** | Mocked transport (9 tests) | Blocked (needs keys + HTTPS URL) | Dashboard test-mode setup per operator guide | Live keys: **Yes** |
| Redis | Redis-backed limiter code; memory fallback | **No `REDIS_URL`**; real Redis 8.12.2 binary verified locally in staging | Production/managed Redis instance | Staging: provisioned locally; prod: operator | Real server binary (local) | **Yes — 2 workers shared counters** | Provision managed Redis for hosting | **Yes** |
| Alerts | Dispatcher + cooldown + bounded retries | **No destination** (`ALERT_WEBHOOK_URL` unset) | Receiver URL | Operator-chosen receiver | MockTransport unit tests | Local receiver verified | Configure real receiver | **Yes** |
| Prometheus | `/metrics` endpoint + token auth; configs in `ops/prometheus/` | No server deployed | Prometheus host + token file | Operator infra | Endpoint tests | **Real Prometheus 3.17 scrape verified locally** | Deploy server | **Yes** |
| Backups | Disposable drill verified (Step 11) | Supabase server shows `wal_level=logical`, `archive_mode=on` | Backup schedule/retention unconfirmed; no prod restore rehearsal | Supabase dashboard access | Disposable drill | Disposable only | Confirm plan; isolated restore rehearsal | **Yes** |
| Pricing records | Versioned pricing + readiness endpoint | Production: **43 active models, 0 priced** (read-only snapshot) | Approved price sheet | No | Disposable/unit | Readiness vs disposable | Operator price approval + activation | **Yes** |
| Security config | JWT fail-closed, CORS allowlists, security headers, strict prod startup validation | `app_env=development`, localhost CORS origins, JWT set (length-ok), DB SSL require | Production origins/secret values | Secret manager (operator) | Unit tests | Local staging | Set prod values; HSTS behind HTTPS | **Yes** |
| Docker/Compose | `compose.prehosting.yml` + `backend/Dockerfile` added this phase | Docker **not available** in this environment (no CLI) | — | No | YAML validated only | Not executed (no Docker) | Install Docker or use hosting platform | Hosting: **Yes** |
| CI/CD | `.github/workflows/ci.yml` (test + manual PG job) | Not a git repository locally; workflow **never executed on GitHub** | First push/run | GitHub repo (operator) | Suite runs locally (373+ passed) | — | Push + confirm green run | No |
| Tests/scripts | Full suite + `scripts/prehosting_*.ps1` | Local venv Python 3.12 | — | No | **Yes (primary evidence)** | Local staging stack | Run `prehosting_verify.ps1` | No |

## Environment facts (presence only)

- Env present: TB key, Gemini key, JWT secret, DB credentials (production
  Supabase via pooler). Absent: Razorpay keys/webhook secret, `REDIS_URL`,
  `ALERT_WEBHOOK_URL`, `METRICS_TOKEN`, `SUPABASE_ACCESS_TOKEN`.
- Tooling absent: Docker, Supabase CLI, redis-server (binary fetched for
  staging verification only), ngrok/cloudflared, git repository.
- `.env.example` now covers all current settings incl. payments/Redis/
  alerting/metrics placeholders; `.env.staging.example` added for staging.

## Net assessment

Everything safely completable without external accounts was completed and
verified locally/disposably in this phase. All remaining rows need either
operator-held accounts (Supabase staging, Razorpay merchant, Redis host,
notification receiver, hosting/domain) or production approvals (migration,
pricing activation, live payments). Nothing was mocked and then claimed
as external verification.
