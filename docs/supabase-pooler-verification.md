# Supabase Pooler Verification

Date: 2026-12-14 · Classification of real-pooler verification: **UNVERIFIED**
(no staging project/credentials exist in this environment — see §4).

## 1. Connection-mode decision (official docs, fetched 2026-12-14)

Source: https://supabase.com/docs/guides/database/connecting-to-postgres

| Workload | Supabase-recommended mode | This platform's choice |
|---|---|---|
| Long-running FastAPI workers (persistent backend) | Direct connection, or shared pooler **session mode** on IPv4-only networks | **Session-mode shared pooler** (matches current production shape :5432; direct also acceptable if hosting is IPv6/IPv4-add-on eligible) |
| Serverless/edge functions | Shared pooler transaction mode | Not applicable (no serverless deployment) |
| Alembic migrations | Direct connection | **Direct** (staging dashboard direct string) |
| `pg_dump` / backup / restore | Direct connection | **Direct** (scripts take the staging direct/session string via env) |
| High-load Pro+ | Dedicated pooler (transaction only, PgBouncer ≥1.21, prepared statements OK) | Future option; `prepare_threshold=0` kept regardless (safe in all modes) |

Rationale recorded: the app is transaction-scoped (row locks inside
per-operation transactions, no session state — grep-verified: no advisory
locks, temp tables, LISTEN/NOTIFY, or `SET SESSION` in app code), so
transaction mode would function, but Supabase's documented guidance for
persistent backends is direct/session mode, and session mode removes the
whole class of session-state and pipelining caveats at no cost here.
Runtime may switch to transaction mode later if scale-out demands it —
`prepare_threshold=0` already in place, no code change needed.

## 2. What was verified locally (not pooler evidence)

- SQLAlchemy/psycopg config: pool 5+10, checkout timeout 30s, recycle
  1800s, `pool_pre_ping`, `prepare_threshold=0` connect arg.
- Disposable PostgreSQL 16.2 multi-connection concurrency (11 tests):
  competing reservations, duplicate settlement, settle/release race —
  all invariants held (loopback evidence only).
- Two-process staging (previous phase): shared limits + wallet flows
  over independent connections.

## 3. What remains unverified

Actual Supabase **transaction/session pooler** behavior: connection-string
mode selection in the dashboard, pooler-side connection limits, prepared
statement behavior through Supavisor, reconnect after pooler restart,
pool exhaustion interplay between SQLAlchemy pool and Supavisor pool.
Loopback results are **not** claimed as pooler proof.

## 4. Exact procedure to verify (operator with staging project)

1. Dashboard → staging project → Connect → copy **session pooler** and
   **direct** strings into gitignored `.env.staging`
   (`STAGING_DB_*` from the direct string for migrations/dumps; runtime
   verification uses the session-pooler string — see
   `scripts/supabase_pooler_verify.ps1` header notes).
2. `scripts/supabase_staging_check.ps1` — connectivity/version/revision.
3. `scripts/supabase_pooler_verify.ps1` — concurrency suite (11 tests)
   + pool-exhaustion test against staging.
4. Record: pooler host/port (no credentials), PG version, mode, test
   counts, any pooler errors (`CONNECT_TIMEOUT`, too-many-connections).
5. Only then mark this document's classification updated.
