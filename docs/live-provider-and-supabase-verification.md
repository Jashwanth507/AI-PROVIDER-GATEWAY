# Live Provider and Supabase Verification Report

**Date:** 2026-12-14 · **Scope approved by operator:** direct adapter-layer live
calls only (Top Billing + Gemini, ≤16 output tokens, single attempt, no
retries, no database writes). **Production data modified:** none.

**Final verification phase (same date, separately approved):** Gemini
diagnosis + one retry (`gemini-2.5-flash`, probe-local 60s timeout, ≤16
output tokens); gateway end-to-end billing on a **disposable PostgreSQL
only** (Top Billing, then Gemini); post-fix interrupted-stream confirmation.
Every live call was a single attempt with no automatic retries. Two genuine
streaming defects found by live testing were fixed with regression tests
(see §A). No Supabase SQL was executed; no production prices, wallets, or
data were modified.

Statuses used exactly as specified: `VERIFIED`, `FAILED`,
`BLOCKED — APPROVAL REQUIRED`, `NOT CONFIGURED`, `UNVERIFIED`.

---

## A. Live provider verification

Configuration was inspected by presence/length only — no key values, headers
or secrets were printed at any point, and the live-check script self-verified
that no credential value or `Bearer ` string appeared in its output.

| Provider | Configuration | Live connectivity | Streaming | Usage reporting | Billing (gateway wallet) |
|---|---|---|---|---|---|
| Top Billing (`top_billing`) | **VERIFIED** — `TB_API_KEY` configured; Bearer auth in `integrations/top_billing/client.py`; httpx timeouts 5s connect / 30s read; catalogue has many active `tb-*` models | **VERIFIED** | **VERIFIED** (adapter + gateway) | **VERIFIED** live | **VERIFIED** (gateway e2e on disposable DB) |
| Gemini (`gemini`) | **VERIFIED** — `GEMINI_API_KEY` configured; `x-goog-api-key` header (never URL); 30s production timeout (retry probe used a local-only 60s override, production unchanged); catalogue models present but all inactive | Auth + `list_models` **VERIFIED**; generation **VERIFIED** on retry (see diagnosis) | **VERIFIED** (direct + gateway; content-forwarding fix applied) | **VERIFIED** live (`usageMetadata` -> in/out/total) | **VERIFIED** (gateway e2e on disposable DB) |
| OpenAI (`openai`) | **NOT CONFIGURED** — no API key in environment (catalogue entry is `mock-openai-chat`, `is_mock=true`) | — | — | — | — |
| Anthropic (`anthropic`) | **NOT CONFIGURED** — no API key in environment (catalogue entry is `mock-anthropic-chat`, `is_mock=true`) | — | — | — | — |

### Evidence (approved live calls, 2026-12-14)

- **Gemini `list_models()`**: OK — 50 models returned; key authenticates.
  Selected `gemini-flash-latest` from the live list.
  - Non-streaming `generate`: **failed after 30,366 ms** with adapter
    `ProviderTimeoutError` ("Gemini request timed out") — the adapter's 30s
    timeout. Single attempt; **not retried** per approval scope.
  - Streaming `generate_stream`: **failed after 30,372 ms**, same timeout,
    **0 events** received. Single attempt; not retried.
  - Interpretation: authentication and GET connectivity work; the generation
    endpoints did not respond within 30s for this model/alias at this time.
    Whether the upstream processed (and possibly metered) the timed-out
    requests cannot be determined from the client side — which is precisely
    why no retry was made. Gemini usage extraction therefore remains
    **UNVERIFIED** live (the parsing code is covered by mocked unit tests).
- **Gemini diagnosis + approved retry (final phase)**: adapter inspection
  showed correct endpoint (`:generateContent` / `:streamGenerateContent?alt=sse`),
  payload (`contents` + `generationConfig.maxOutputTokens`), header auth,
  SSE `data:` parsing, `usageMetadata` extraction and per-call httpx client
  cleanup. The only anomaly was first-byte latency >30s for the floating
  `gemini-flash-latest` alias — consistent with upstream latency for that
  alias, not our transport (identical auth/base URL succeeded for
  `list_models`; Top Billing completed in ~3s on the same stack). Approved
  retry plan executed exactly as specified: exact model `gemini-2.5-flash`
  (script first re-verified its presence in the free live `list_models()`
  response — present, 50 models — with an abort-without-substitution rule),
  probe-local 60s timeout via constructor argument (production default
  remains 30s), `maxOutputTokens=16`, one attempt per mode, no retries.
  Cost cannot be reliably estimated (account-tier dependent; ~8–11 input +
  ≤16 output tokens, sub-cent at published rates); the two earlier timed-out
  attempts may already have been metered upstream — unknowable client-side.
  - Non-streaming: **OK in 1,653 ms** — served `gemini-3.5-flash-lite`
    (upstream mapped the request; adapter correctly reports the served
    `modelVersion`), `finish=STOP`, usage **in=8, out=10, total=18**.
  - Streaming: **OK in 1,125 ms** — events `usage, usage, usage, done`,
    gaps 48/0/1 ms, served `gemini-2.5-flash`, `finish=STOP`, final usage
    **in=8, out=3, total=11**, content delivered, clean close. Note Gemini
    attaches `usageMetadata` to every SSE chunk, so chunks classify as
    `USAGE` events (content still delivered by the adapter).
  - Conclusion: earlier timeout was alias-specific upstream latency.
    Gemini generation, streaming and usage reporting are now **VERIFIED** live.
- **Top Billing non-streaming** (`tb-deepseek-v4-flash`, max 16 output
  tokens): OK in 3,360 ms — `provider=top_billing`, served model reported
  with `tb-` prefix (full string obscured by output redaction in the captured
  log), `finish_reason=stop`, usage **in=11, out=3, total=14**, upstream
  request id present, content `"Hi there!"`.
- **Top Billing streaming**: OK in 2,150 ms — event sequence
  `start, delta, delta, delta, finish, usage, done`; usage event
  **in=11, out=4, total=15**; `finish_reason=stop`; generator closed cleanly
  after exhaustion. Inter-event gaps were ~0 ms (the 4-token response arrived
  in one burst), so incrementality is proven at the adapter event level, not
  by wall-clock spacing on this tiny response.
- **Error sanitization**: adapter errors surfaced only fixed safe messages
  and provider codes (e.g. `"Gemini request timed out"`); no upstream bodies,
  headers or credentials were exposed. Self-check output: no secret values,
  no `Bearer` strings.

### Gateway end-to-end billing verification (disposable PostgreSQL) — VERIFIED

Run through the real FastAPI app (uvicorn, loopback HTTP) against a
**disposable** PostgreSQL 16.2 instance: fresh embedded data directory under
the OS temp dir, database `gateway_wallet_test` on `127.0.0.1` (ephemeral
port), with scripted guards asserted before any DDL — database name contains
`test`, host loopback-only, and parsed (host, port, database) identity
verified different from the production Supabase identity captured before any
settings override. Production Supabase was never connected to; the streaming
finalizer's session factory was bound to the disposable engine. Seeded
disposable-only data: test tenants, API keys (plaintexts kept in-memory
only), wallets (₹10 / ₹0), catalogue provider+model, developer price
(₹10/₹20 per million). The instance was stopped and its data deleted after
the run; no production prices or credits were created or changed, and no
customer wallet/key was used.

- **Top Billing non-streaming**: 200, settled atomically — ledger
  reservation+settlement+release (1 each), `pricing_version` = seeded
  version, usage costs persisted (charge ₹0.000190 from 11 in / 4 out),
  wallet ₹10 → ₹9.999810, reserved ₹0. **VERIFIED**
- **Insufficient balance**: ₹0 disposable tenant → **402 before provider
  invocation**; zero ledger rows, balance/reserved unchanged. **VERIFIED**
- **Top Billing streaming**: full SSE consumed ending `data: [DONE]`,
  settled (ledger 1/1/1), reserved ₹0. **[DONE] emitted only after
  finalization. VERIFIED**
- **Interrupted streaming**: first attempt(s) exposed a genuine defect —
  after client disconnect the request stayed `reserved/started` with its
  hold preserved (money-safe) but never finalized: (1) the generator
  awaited upstream `aclose()` before finalizing, and (2) Starlette 1.10's
  `StreamingResponse` on ASGI ≥2.4 abandons the body iterator on send
  failure without closing it. **Fixes (minimal, in `chat_gateway.py`):**
  finalize synchronously before any await + bounded (5s) upstream close;
  disconnect polling (`request.is_disconnected`) while awaiting upstream
  events, including priming; and a disconnect watchdog that closes the
  inner generator when the consumer abandons it at a yield. Post-fix live
  confirmation: disconnect after first chunk finalized to
  `reconciliation_required` / `interrupted` with the ₹0.005196 hold
  preserved and no charge. Four regression tests added (hanging-close
  cancellation, polling finalization, watchdog abandonment, usage-event
  formatting). **VERIFIED post-fix** (pre-fix behavior FAILED as described).
- **Gemini gateway e2e** (run only after direct retry success): non-streaming
  settled (served `gemini-3.5-flash-lite`, wallet ₹9.999860); streaming
  settled with `[DONE]` last. Live testing also exposed a formatting defect:
  Gemini's per-chunk `usageMetadata` made every chunk a `USAGE` event and
  the formatter cleared `choices`, dropping streamed content (billing was
  unaffected). **Fix:** `_format_stream_event` now only clears `choices`
  for pure usage-only events. Post-fix live stream: content deltas present
  alongside usage, settled, reserved ₹0. **VERIFIED post-fix.**
- **Idempotency**: duplicate admin settle on an already-settled request
  returned `idempotent=true` with balance and ledger counts unchanged;
  release-after-settle correctly rejected **409**. No provider call involved.
  **VERIFIED**

Remaining production note (unchanged, by design): production still has **no
active developer prices** and was not modified during this verification;
the disposable-database path above is how live billing was verified without
touching it.

---

## B. Supabase permission verification (strictly read-only)

Method: SELECT-only queries inside `SET TRANSACTION READ ONLY`
(proof: `current_setting('transaction_read_only') = on`). No DDL/DML was
issued. `alembic current`/`heads` are read-only inspections.

### Database identity (redacted)

- Host: Supabase pooler (ap-northeast-1) · Port: 5432 · Database: `postgres`
- Current/session user: `postgres` (login, **BYPASSRLS**, not superuser;
  also CREATEROLE/CREATEDB/REPLICATION — Supabase defaults for this role)
- PostgreSQL **17.12**
- Alembic live revision `d1777fae1e0b` = local head `d1777fae1e0b` ✓

### RLS and policies — VERIFIED (with notes)

- 12 public application tables (`alembic_version`, `api_keys`, `api_requests`,
  `model_prices`, `models`, `providers`, `routing_rules`, `tenants`,
  `transactions`, `usage_records`, `users`, `wallets`): **all owned by
  `postgres`, RLS enabled on all 12, forced on none, 0 policies**.
  - No-policy + RLS-enabled = default-deny for non-bypass roles (defense in depth).
  - Backend role bypasses RLS by design; application-level tenant scoping is primary.
- `public.rls_auto_enable()` is a Supabase event-trigger function
  (SECURITY DEFINER, `search_path` pinned to `pg_catalog`) whose only action
  is *enabling* RLS on newly created public tables (event trigger
  `ensure_rls`, enabled). Benign and protective — **VERIFIED**.

### Effective table privileges — VERIFIED (no client access)

Probed with `has_table_privilege` for every table × privilege
(`SELECT INSERT UPDATE DELETE TRUNCATE REFERENCES TRIGGER MAINTAIN`, MAINTAIN
included — server is PG 17):

- `anon`: **none** on all 12 tables · `authenticated`: **none** ·
  `service_role`: **none** (despite its BYPASSRLS attribute, it holds no
  privileges on app tables, so PostgREST-style access fails at the privilege
  check) · `PUBLIC`: no grants (`information_schema.table_privileges` empty).
- In particular **TRUNCATE / REFERENCES / TRIGGER / MAINTAIN are not granted
  to any client role on any app table** — the earlier hardening migration's
  intended state is confirmed live, not assumed.
- Backend role (`postgres`): full privileges on all tables (by design).
- Note: `model_prices.relacl` is `null` (no explicit ACL — its effective
  privileges come from the default ACL below and are owner-only, confirmed by
  probe). Safe today; an explicit owner-only ACL would be more consistent.

### Default privileges (`pg_default_acl`) — VERIFIED with one residual note

- No global default ACLs exist.
- For role **`postgres`** (the backend/migration object creator) in `public`:
  tables `{postgres=arwdDxtm/postgres}` only — **future app tables get no
  client privileges** ✓ (hardening intact for the actual creator).
- **Residual note**: for role **`supabase_admin`** in `public`, default ACLs
  still grant `anon/authenticated/service_role = arwdDxtm` (incl. TRUNCATE
  etc.) on tables *that role creates*. Supabase platform schemas
  (`storage`, `graphql`, `realtime`, `auth`, `extensions`) carry similar
  platform defaults. This does **not** affect current app tables (all owned
  by `postgres`, probed safe above) and backend migrations run as `postgres`,
  but any future public table created under a `supabase_admin` session would
  inherit full client grants. Proposed scoped SQL is in §D — **not executed**.
- Sequences: **none exist in `public`** (UUID keys) — no sequence-privilege surface.
- Functions in `public`: only `rls_auto_enable` (above).
- Schema `public`: owner `pg_database_owner`; `USAGE` for
  `anon/authenticated/service_role`/PUBLIC, **`CREATE` denied** to client roles ✓.

### Tenant isolation (code) — VERIFIED

- Tenant/role always come from the **database** user record
  (`auth/dependencies.py:get_current_user` reads `User` by JWT `sub`; token
  claims are never trusted for tenant/role).
- Developer wallet endpoints take tenant from the authenticated **API key**
  context only (`GET /v1/wallet`, transactions) — no client-supplied tenant.
- **All** admin surfaces require `require_super_admin`: wallet admin/pricing
  (`routes/wallet.py`), catalogue admin (`routes/models.py`), and all four
  reconciliation endpoints (`routes/reconciliation.py` — GET inspect, settle,
  release, keep-pending). API keys cannot satisfy `require_super_admin`.
- Combined with the privilege audit (client roles hold **zero** table
  privileges), there is no direct-database bypass of backend authorization.

---

## C. Automated testing (2026-12-14, project venv Python 3.12.10)

| Run | Passed | Failed | Skipped | Warnings |
|---|---|---|---|---|
| Full backend suite with disposable PostgreSQL configured (final phase) | **318** | 0 | 4 | 1 (pre-existing Starlette deprecation) |
| Full backend suite, disposable PG not configured (earlier run) | **303** | 0 | 15 | 1 |
| PostgreSQL wallet-concurrency (disposable PG 16.2, final phase) | **11** | 0 | 0 (when configured) | 1 |
| Gateway streaming tests incl. 4 new regression tests (final phase) | **16** | 0 | 0 | 1 |
| Live opt-in tests (`test_gateway_live`, `test_gateway_stream_live`) | — | — | 2 (skipped by design; superseded by approved live calls above) | — |

318 = 303 SQLite baseline + 11 PostgreSQL concurrency + 4 new streaming
regression tests added this phase (finalize-before-close under cancellation,
usage-event content forwarding, disconnect polling, abandonment watchdog).
Skips in the configured run: 2 live opt-ins and 2 Supabase-connection
opt-ins (`TEST_DATABASE_URL` unset — correctly never aimed at production).

Code changed this phase (each with regression tests, full suite re-run green):
`app/services/chat_gateway.py` (finalize-before-close with bounded upstream
close; usage-event formatting preserves content; `is_disconnected` polling
in priming + consume loop; disconnect watchdog closing the inner generator)
and `app/api/routes/chat.py` (passes `request.is_disconnected`). No timeout
defaults, pricing, wallet, auth or migration changes; the Gemini 60s timeout
was a probe-local constructor argument only — production default remains 30s.
Two earlier operational notes stand: Gemini generation exceeding 30s was
alias-specific upstream latency (resolved by model selection, see §A), and
timeouts fail safe in this gateway (reservation held → reconciliation, never
double-charged).

---

## D. Remaining blockers and proposed SQL (NOT executed)

- **Gemini generation/streaming**: **VERIFIED** — diagnosis in §A; approved
  retry on `gemini-2.5-flash` succeeded in both modes with live usage, and
  gateway e2e (disposable DB) settled in both modes.
- **Gateway end-to-end live billing + streaming settlement**: **VERIFIED**
  on disposable PostgreSQL for Top Billing and Gemini (§A), including the
  post-fix interrupted-stream finalization. Production pricing/wallets were
  not touched (production still has no active prices, by design).
- **OpenAI / Anthropic**: `NOT CONFIGURED` — supply keys to verify.
- **Supabase `supabase_admin` future-object defaults (hardening proposal,
  for your review/approval only — nothing was executed):**

  ```sql
  -- Scope: dangerous-four only, public schema only, supabase_admin-created
  -- objects only. Leaves platform DML defaults untouched.
  ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public
      REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON TABLES
      FROM anon, authenticated, service_role;
  ```

  Optional consistency item (no security effect today): give `model_prices`
  an explicit owner-only ACL like the other tables.

  **Review of the proposed SQL (read-only analysis; NOT executed —
  `BLOCKED — APPROVAL REQUIRED`):**
  - *Correct target*: `ALTER DEFAULT PRIVILEGES … FOR ROLE supabase_admin`
    scopes the change to objects created by `supabase_admin` — the exact
    creator whose `public` defaults still grant client roles
    `arwdDxtm`. The backend/migration creator `postgres` already defaults
    to owner-only in `public`, so application migrations are unaffected.
  - *Correct scope*: `IN SCHEMA public` only, and only the dangerous four
    (`TRUNCATE, REFERENCES, TRIGGER, MAINTAIN`) are revoked — the remaining
    platform DML defaults (`SELECT/INSERT/UPDATE/DELETE`) for
    `supabase_admin`-created objects are untouched, so Supabase platform
    surfaces (PostgREST exposure patterns in its own schemas, which are
    separate `pg_default_acl` rows) are not disturbed.
  - *Existing objects unaffected*: default privileges apply only to objects
    created **after** execution. All 12 current app tables are owned by
    `postgres` with probed-safe ACLs and would not change.
  - *Before*: `supabase_admin`/`public`/tables →
    `{postgres=arwdDxtm, anon=arwdDxtm, authenticated=arwdDxtm, service_role=arwdDxtm}`.
    *After*: client roles → `{arwd}` (no TRUNCATE/REFERENCES/TRIGGER/MAINTAIN)
    on future `supabase_admin`-created public tables only.
  - *Execution caveat*: `ALTER DEFAULT PRIVILEGES FOR ROLE …` generally
    requires role membership or superuser; the backend `postgres` role is
    not a superuser, so execution may need to run as a Supabase admin role.
    Verify membership first; do not execute blindly.
  - *Residual note*: even after this change, future
    `supabase_admin`-created public tables would still default-grant DML to
    client roles, mitigated by the verified `rls_auto_enable` event trigger
    (RLS enabled on new public tables; 0 policies = default-deny) — defense
    in depth, with the dangerous-four (which ignore RLS, e.g. TRUNCATE)
    removed. No execution was performed in this phase.

---

## E. Final assessment

**Partially Verified**

- ✅ Supabase permissions/RLS/tenant isolation: **VERIFIED** read-only, with
  one scoped future-object hardening proposal reviewed above and still
  awaiting your explicit approval (**BLOCKED — APPROVAL REQUIRED**; nothing
  was executed).
- ✅ Top Billing live (connectivity, normalization, streaming, usage):
  **VERIFIED**, including gateway end-to-end billing on disposable PostgreSQL
  (non-streaming settle, insufficient-balance rejection, streaming settle,
  idempotency) and post-fix interrupted-stream finalization.
- ✅ Gemini live: earlier alias timeout **diagnosed** (upstream latency for
  `gemini-flash-latest`); approved retry on `gemini-2.5-flash` **VERIFIED**
  in both modes with live usage, plus disposable-DB gateway e2e. Two
  streaming defects found en route (finalize-before-close/disconnect
  abandonment; usage-event content drop) were fixed with regression tests
  and re-verified live.
- ❌ OpenAI / Anthropic: **NOT CONFIGURED** (no keys) — the only remaining
  unverified providers.
- Automated regression (final): **318 passed / 0 failed / 4 skipped / 1
  warning** with disposable PostgreSQL configured (11/11 concurrency tests
  included).

---

## F. Step 6 closure — Provider Adapter Architecture

**STEP 6 — COMPLETED FOR CONFIGURED PROVIDERS**

Completed items (evidence in §A–§C above; this report is preserved in full,
including live results, the Gemini timeout diagnosis and recovery, both
streaming bug-fix records, disposable-PostgreSQL billing results, regression
counts, PostgreSQL concurrency results, and remaining limitations):

- `BaseProvider` architecture (`app/providers/base.py`): normalized
  `ProviderRequest`/`ProviderResponse`/`ProviderStreamEvent` contracts.
- Provider registry (`app/providers/registry.py` + `dependencies.py`):
  per-request assembly, LIVE/MOCK separation, `is_configured()` gating.
- Top Billing adapter (`app/providers/topbilling.py` +
  `app/integrations/top_billing/`): Bearer auth, OpenAI-compatible payloads,
  SSE forwarding, idempotency keys, sanitized error translation.
- Gemini adapter (`app/providers/gemini.py`): `x-goog-api-key` header auth,
  `generateContent` / `streamGenerateContent?alt=sse`, payload translation.
- Non-streaming response normalization (served model never replaced by the
  requested model) and streaming response normalization (START/DELTA/FINISH/
  USAGE/DONE events, raw-event forwarding where applicable).
- Provider usage extraction in both modes (Top Billing token fields;
  Gemini `usageMetadata`), feeding Decimal wallet settlement.
- Provider error and timeout handling: sanitized provider-neutral errors,
  upstream 429 mapping, httpx timeouts (Top Billing 5s/30s; Gemini 30s
  production default), fail-safe billing (timeout/ambiguity holds the
  reservation for reconciliation — never double-charges).
- Streaming connection cleanup: per-call clients/stream contexts, bounded
  upstream close, finalize-before-close ordering, disconnect polling and
  watchdog (see §A defects fixed).
- Live Top Billing verification: **VERIFIED** (direct + gateway).
- Live Gemini verification: **VERIFIED** on `gemini-2.5-flash` after
  alias-latency diagnosis (direct + gateway).
- Gateway billing integration verified against disposable PostgreSQL:
  reserve → settle/release → usage/pricing-version persistence, streaming
  settlement, insufficient-balance pre-provider rejection, interrupted →
  reconciliation, duplicate-operation idempotency.

Optional providers (separate from Step 6 completion; the initial release
supports Top Billing and Gemini):

- **OpenAI — OPTIONAL — NOT CONFIGURED.** Adapter implemented and
  unit-tested; requires an OpenAI API key before live verification.
- **Anthropic — OPTIONAL — NOT CONFIGURED.** Adapter implemented and
  unit-tested; requires an Anthropic API key before live verification.

These are not blockers for Step 6 completion.

Supabase security evidence (§B, preserved unchanged): existing application
table permissions verified read-only on PostgreSQL 17.12; RLS enabled on all
12 application tables; no unintended client-role table privileges found
(including TRUNCATE/REFERENCES/TRIGGER/MAINTAIN and PUBLIC grants); the
optional future-object default-privilege SQL was reviewed but **NOT
executed** — any future SQL execution requires separate explicit approval.

Step 6 completion does **not** imply production readiness. Deployment
readiness is tracked separately in `docs/deployment-readiness.md`, where
untested items remain **UNVERIFIED**.
