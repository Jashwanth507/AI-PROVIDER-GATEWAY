# Complete Project Re-Audit Report

Date: 2026-12-15 · Auditor: OpenCode agent (evidence-only; every result below was
observed in this session) · Scope: whole repository at commit `3327630` (main).

Sections: **A** Summary · **B** Dec 14 work · **C** Backend · **D** Database ·
**E** External services · **F** Benchmark · **G** Frontend · **H** Streaming ·
**I** Security · **J** Tests · **K** GitHub · **L** Production readiness ·
**M** Roadmap. Findings get severities and IDs (`F-xx`); the "Fixes Applied"
table is appended in Phase 2.

## A. Summary

| # | Area | Status | Evidence (this session) |
|---|---|---|---|
| 1 | Backend API | VERIFIED | 50 OpenAPI paths render; full suite green |
| 2 | Database | VERIFIED (disposable) | upgrade from empty → `8f3d2a5b7c9e`; `alembic check`: no drift; 16 tables, 59 indexes, 27 FKs, 62 unique, 43 check constraints |
| 3 | Tests | VERIFIED | 381 passed, 16 skipped, 0 failed; PG concurrency 11/11 + pool 1/1 on PostgreSQL 16.2 (disposable) |
| 4 | Security | PARTIALLY VERIFIED | 2 Medium, 3 Low, 3 Info findings (Section I); no committed secrets in tree or history |
| 5 | Frontend | NOT IMPLEMENTED | `frontend/` has 0 files |
| 6 | External services | EXTERNAL CONFIG PENDING | Razorpay keys, Supabase staging, alert URL, managed Redis absent (Section E) |
| 7 | Production | NOT READY | pricing 0/43, migrations not applied, hosting/domain absent (Section L) |

## B. December 14 work

| Item | Implemented | Mocked tests pass | Really verified (this environment) | Not configured |
|---|---|---|---|---|
| Razorpay payments | Yes (`app/payments/razorpay.py`, `app/services/payments.py`) | Yes (9 payment tests) | Unconfigured webhook fails closed (503) | Keys/webhook secret absent → live sandbox BLOCKED |
| Redis rate limiting | Yes (`app/core/rate_limit.py`) | Yes | Real Redis 8.12.2 ACL user, 2 workers, shared counter 5→429×2, outage policy, restart recovery (19/19 checks, `docs/three-services-completion-report.md`) | `REDIS_URL` absent in app runtime; managed Redis pending |
| Alert webhook | Yes (`app/services/alerting.py`) | Yes | Delivered to **local** receiver; bounded retry (`attempts=2`); recovery after failure | Real external destination absent |
| Supabase staging | Scripts + runbooks only | N/A | Disposable-PG script chain (backup→restore→integrity) | No staging project/CLI/token here → BLOCKED |
| Pre-hosting files | Yes (`compose.prehosting.yml`, Dockerfile, env templates, PowerShell, Prometheus configs) | N/A | YAML validated; local two-worker stack verified | Docker absent → Compose stack unexecuted |

Notes: the Dec 14 staging Redis run originally failed (window ACL missing `+incrby`,
Windows config path); fixed and re-run 19/19 today. All three services are
honestly: Redis = locally verified, alerts = dispatcher verified (external
pending), Razorpay = externally blocked.

## C. Backend

- **Providers/streaming**: adapters for Top Billing, Gemini, OpenAI, Anthropic, mock;
  SSE streaming on `/v1/chat/completions`, `/v1/responses`, `/v1/messages`.
- **Catalogue**: re-sync preserves admin `is_active` (code comment + logic at
  `app/services/catalogue.py:139`); `alembic check` shows no model/migration drift.
- **Routing**: paid-request safety documented in `app/routing/engine.py` header;
  retries only for retryable-unavailable codes; timeouts are not blindly retried.
- **Metering**: usage from provider-reported tokens only; cost vs developer charge
  kept separately on `usage_records`/`api_requests`.
- **Wallet**: `Decimal` money, immutable ledger, `with_for_update()` row locks,
  `charge > reserved` raises (fail-closed, `app/services/wallet.py:405-409`),
  idempotent operations, PG concurrency 11/11.
- **Ops**: `/health/live`, `/health/ready`, `/metrics` (token or super-admin),
  rate limiting, JSON logs with redaction, security headers, CI workflow.
- Findings: F-01 (CORS headers), F-05 (Dockerfile root user), F-08 (Info).

## D. Database

- Single Alembic head: `8f3d2a5b7c9e` (9 revisions).
- Upgrade from empty on disposable PostgreSQL 16.2: PASS → `8f3d2a5b7c9e (head)`.
- `alembic check`: "No new upgrade operations detected" (models == migrations).
- Objects: 16 tables, 59 indexes, 27 foreign keys, 62 unique constraints,
  43 check constraints.
- `sql/rls_policies.sql` is deliberately **not** applied by Alembic; on the
  disposable DB `rls_enabled_tables=0` because it was never run (expected).
- Privilege hardening migration `c036665f1f41` revokes TRUNCATE/REFERENCES/TRIGGER/
  MAINTAIN from Supabase client roles and from future-table defaults; intact.
- Finding F-02: the RLS policy file predates newer tenant-owned tables
  (`payments`, `tenant_webhooks`, `webhook_deliveries`).
- Production remains at `d1777fae1e0b` (untouched; migration requires approval).

## E. External services

| Service | State here | Classification |
|---|---|---|
| Supabase staging project | No CLI, access token, or staging credentials exist | EXTERNAL CONFIG PENDING (BLOCKED) |
| Pooler verification | Only loopback PG tested; pooler behavior unproven | EXTERNAL CONFIG PENDING |
| Razorpay sandbox | No test keys; no HTTPS tunnel tooling installed (no ngrok/cloudflared/Docker) | EXTERNAL CONFIG PENDING |
| Alert destination | No real webhook URL; local receiver only | EXTERNAL CONFIG PENDING |
| Redis (runtime) | Not configured in `backend/.env`; real local Redis verified | EXTERNAL CONFIG PENDING |
| Prometheus server | Configs present, no server deployed | EXTERNAL CONFIG PENDING |

Manual steps: `docs/pre-hosting-operator-guide.md`,
`docs/supabase-staging-completion-report.md`,
`docs/three-external-services-audit.md` §5.

## F. Benchmark (docs/topbilling-product-benchmark.md)

Scripted check of 33 claims: all YES except the documented gaps.
Supported: Chat Completions, Responses, Messages, Models, key CRUD/expiry/
IP-allowlist/spend-caps, tenant monthly cap, wallet/reservations/transactions,
top-ups + Razorpay webhook, request inspection, tenant webhooks, reconciliation,
analytics, pricing, admin wallets/payments, operations overview, alerts test/
evaluate, metrics, health live/ready.
Unsupported/missing: **Embeddings**, admin users listing, admin tenants listing,
routing-rules admin API, audit-log API, invoice API, session spend caps,
TPM/concurrent-stream project limits, response-replay idempotency, admin MFA,
public status page, per-key configurable RPM.

## G. Frontend

`frontend/` contains 0 files: **NOT IMPLEMENTED**. No React app, no screens, no
API client. Screen → API mapping is delivered in `docs/frontend-api-contract.md`
(Phase 3).

## H. Streaming

- Backend SSE streaming exists and is tested (`tests/test_gateway_stream.py`,
  `tests/test_protocols.py`): chat, responses, messages; disconnect handling,
  settlement before upstream close, watchdog behavior.
- Frontend streaming integration: **NOT IMPLEMENTED** (no frontend). SSE contract
  and a fetch + ReadableStream example are in `docs/frontend-api-contract.md`.

## I. Security findings

| ID | Severity | Finding | Files | Repro | Fix |
|---|---|---|---|---|---|
| F-01 | Medium | CORS `allow_headers` omits `x-api-key`, so browser preflight rejects Messages-API calls using Anthropic-style auth (playground/admin UI) | `backend/app/main.py:99` | `OPTIONS /v1/messages` with `Access-Control-Request-Headers: x-api-key` → header absent from `Access-Control-Allow-Headers` | Add `x-api-key` to allow_headers + regression test |
| F-02 | Medium | `sql/rls_policies.sql` covers only the original 8 tenant tables; newer tenant-owned tables (`payments`, `tenant_webhooks`, `webhook_deliveries`) have no policies if client roles ever get access | `backend/sql/rls_policies.sql` | Compare table list in file vs `app/models` tenant-owned tables | Add policies + document platform-internal exclusions |
| F-03 | Low | `backend/.env.example` omits 9 settings (e.g. `TRUST_PROXY_HEADERS`, `SPEND_WARNING_RATIO`, routing/breaker knobs) | `backend/.env.example` | Script diff of `Settings.model_fields` vs template keys | Add with defaults/comments |
| F-04 | Low | Stale docs: README links `frontend/README.md` (does not exist); deployment-readiness rows 17–20 still say no rate limiter / old health endpoints / no backup drill | `README.md:21`, `docs/deployment-readiness.md:17-20` | Read the lines | Update wording to current verified state |
| F-05 | Low | Docker image runs as root (no `USER` in Dockerfile) | `backend/Dockerfile` | Read file | Add non-root user (build unverified without Docker) |
| F-06 | Info | `gateway_rate_limit_store_up` starts optimistic (1) before the first Redis operation in a fresh process | `backend/app/core/rate_limit.py:116` | Inspect | Noted; recovers on first operation |
| F-07 | Info | No admin APIs for dashboard screens: users, tenants, routing rules, audit logs, invoices | OpenAPI paths | Route inventory | Documented in frontend contract |
| F-08 | Info | FastAPI 0.168 keeps included routers lazy in `app.routes`; use `app.openapi()` for route enumeration | N/A | `len(app.routes)` = 5 while OpenAPI has 50 paths | Not a bug; tooling note |

Positive evidence: tenant id always from DB rows (never token claims);
constant-time API-key hash compare; JWT algorithms pinned to HS256/384/512 with
required claims; Argon2id passwords; `X-Forwarded-For` trusted only with
`TRUST_PROXY_HEADERS=true`; production startup fails closed on weak config;
secrets scan of tracked tree and full git history found **no real secrets**
(only deliberate fake fixtures such as `aig_live_deadbeef…`, `rzp_test_1234…`,
`hooks.slack.com/services/T000/B000/xxxx`).

## J. Tests

| Run | Passed | Failed | Skipped | Warnings | Environment |
|---|---|---|---|---|---|
| Full suite (before fixes) | **381** | 0 | 16 | 0 | Local venv, SQLite fixtures |
| Wallet concurrency (`-m integration`) | **11** | 0 | 0 | 0 | Disposable PostgreSQL **16.2** |
| Pool exhaustion | **1** | 0 | 0 | 0 | Same disposable PG |

Skipped tests are opt-in only: 2 live gateway (paid credits), 2 Supabase
integration (no staging), 11 wallet concurrency + 1 pool (require
`WALLET_TEST_DATABASE_URL`). No test was deleted or weakened.

## K. GitHub

- Remote `origin` = `https://github.com/JashwanthM15/AI---PROVIDER---GATEWAY`.
- `main` tracks `origin/main`; latest pushed commit `3327630` (CI dependency fix).
- CI failure on `8ec3004` was root-caused and fixed (tests depended on local
  `.env` provider keys; clean-checkout reproduction now 381 passed).
- Working tree clean at audit start.

## L. Production readiness

NOT READY. Blockers: production migration approval (`7c1a9e2b4d6f`,
`8f3d2a5b7c9e` not applied; prod at `d1777fae1e0b`), pricing 0/43 models active,
Razorpay live keys unverified, Supabase staging/pooler/backup rehearsal pending,
managed Redis/alert destination/Prometheus server not deployed, domain/HTTPS/
hosting not chosen. Production DB was not modified (read-only snapshot only).

## M. Roadmap

1. Fix F-01…F-05 (this session; Phase 2).
2. Frontend handoff: `docs/frontend-api-contract.md`, `openapi.json`,
   `frontend/src/api/types.ts`, dev seed script.
3. Operator: Supabase staging project → pooler verify → backup/restore rehearsal.
4. Operator: Razorpay test keys + alert URL + managed Redis.
5. Pricing approval + production migration approval + hosting/domain.

## Fixes Applied

| ID | Severity | Fix | Proof (test) | Commit | Result |
|---|---|---|---|---|---|
| F-01 | Medium | Added `x-api-key` to CORS `allow_headers` (`backend/app/main.py`) | `test_cors_preflight_allows_x_api_key_header` — fails with the fix reverted, passes with it | `2ae4726` | FIXED |
| F-02 | Medium | Added RLS policies for `payments`, `tenant_webhooks`, `webhook_deliveries`; documented platform-internal exclusions (`backend/sql/rls_policies.sql`) | `tests/test_rls_policies.py` (3 tests) — drift guard fails on the pre-fix file | `dbf2f42` | FIXED |
| F-03 | Low | Documented all 61 settings in `.env.example`; replaced real Supabase host/project ref with placeholders | `tests/test_config_template.py` (coverage + placeholder + no-secret tests) | `517e9a7` | FIXED |
| F-04 | Low | Updated README frontend note and stale deployment-readiness rows 17–20; updated head reference | Verified by grep: 0 stale claims remain | `4c850c0` | FIXED |
| F-05 | Low | Dockerfile now creates and switches to unprivileged `appuser`; file ownership set | `test_dockerfile_runs_as_non_root` (build itself unverified: no Docker here) | `cdef858` | FIXED (build unverified) |
| F-06 | Info | None | Noted: optimistic `store_up` until first Redis operation | — | ACCEPTED (by design) |
| F-07 | Info | None | Missing admin screens documented in `docs/frontend-api-contract.md` §6 | — | DOCUMENTED |
| F-08 | Info | None | Tooling note: use `app.openapi()` for route enumeration | — | ACCEPTED |

Full suite after every fix: 381 → 382 (F-01) → 385 (F-02) → 388 (F-03)
→ 389 (F-05); 0 failed, 16 skipped (opt-in only) at each step. F-04 is
docs-only. No test was deleted, skipped or weakened; no regression occurred.
