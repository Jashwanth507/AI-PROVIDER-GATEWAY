# Supabase Staging Audit

Date: 2026-12-14 · Companion: `docs/supabase-staging-completion-report.md`,
`docs/supabase-pooler-verification.md`,
`docs/supabase-backup-restore-runbook.md`,
`docs/supabase-restore-verification-report.md`.

## Existing project architecture

FastAPI (uvicorn, one app process locally) → SQLAlchemy 2.x + psycopg 3
sync sessions per request (`app/db/session.py`), engine pool 5 + overflow
10, timeout 30s, recycle 1800s, `pool_pre_ping`, `prepare_threshold=0`.
Production DB (from `.env`, presence-checked only): Supabase pooler host,
database `postgres`, PostgreSQL **17.12**, WAL logging `logical`,
`archive_mode=on`. App env is `development` locally; no staging
environment variables exist in this workspace.

## Current database configuration

- **Production**: single Supabase project (pooler :5432 session mode by
  port/host shape). Alembic revision `d1777fae1e0b` (read-only verified).
  Local head `8f3d2a5b7c9e`.
- **Staging**: **does not exist** in this environment — no Supabase CLI,
  no `SUPABASE_ACCESS_TOKEN`, no `STAGING_DB_*`/`DATABASE_URL` env vars.
  Creation requires the operator's Supabase account (see completion
  report for exact steps; recommended region `ap-northeast-1` to match
  the production pooler geography already in use — a staging choice, not
  a final production-region decision).

## Required staging configuration

Dedicated project → Connect dialog strings (never guessed):
transaction-pooler string for runtime verification, session-pooler/direct
string for migrations and `pg_dump`. Staging env lives in gitignored
`.env.staging` (template `.env.staging.example`): `STAGING_DB_HOST/PORT/
NAME/USER/PASSWORD/SSLMODE` consumed by `scripts/supabase_*.ps1`.
Application code itself needs **no** Supabase API keys (backend connects
via Postgres only; Data API/anon keys are not used by this codebase).

## Existing migration state

Full history (9 revisions): initial → auth/api-key → catalogue metadata →
routing decisions → streaming/usage idempotency → wallet billing
(`d1777fae1e0b`) → payments (`7c1a9e2b4d6f`) → spend caps/webhooks
(`8f3d2a5b7c9e`, current head). Upgrade-from-empty and downgrade/upgrade
verified on disposable PostgreSQL 16.2. Note: the hardening migration
assumes Supabase roles (`anon`, `authenticated`, `service_role`) exist —
create them (NOLOGIN) on vanilla PostgreSQL targets before upgrading.

## Required connection mode

Per official Supabase docs (fetched 2026-12-14,
`supabase.com/docs/guides/database/connecting-to-postgres`):

- **App runtime (persistent FastAPI workers)**: direct connection, or
  shared pooler in **session mode** on IPv4-only networks — both preserve
  a single session. Our app is transaction-scoped with no session state
  (no advisory locks/temp tables/SET SESSION anywhere — grep-verified),
  so transaction mode would also function, but session mode is the
  documented recommendation for persistent backends and matches the
  current production shape (port 5432 pooler). Decision recorded in the
  pooler verification doc.
- **Alembic migrations, `pg_dump`, backup/restore**: **direct
  connection** (single persistent session) per Supabase guidance.
- `prepare_threshold=0` retained: required for shared-pooler transaction
  mode, harmless elsewhere; dedicated pooler (PgBouncer ≥1.21) supports
  prepared statements but disabling remains safe.

## Backup options (official docs, fetched 2026-12-14)

Daily physical backups: Pro 7d / Team 14d / Enterprise 30d retention;
**Free tier has no automatic daily backups** — CLI `db dump` manual
exports recommended. PITR is a paid add-on on Pro+ (7d ≈ $100/mo,
14d ≈ $200, 28d ≈ $400). Daily backups exclude custom-role passwords
(reset after restore) and Storage objects (metadata only). Production
project plan is **unknown from this workspace** (no dashboard/API access)
— operator must confirm in Dashboard → Database → Backups. Server-level
read-only signals observed: PG 17.12 (≥15.8.1.079 → physical backups),
`wal_level=logical`, `archive_mode=on`.

## Restore options

Dashboard restore in place (downtime, replaces DB state — never for
staging experiments), **Restore to a new project** (recommended isolation
path), PITR restore to a point (paid), or logical `pg_dump`/CLI dump →
`psql` restore into an isolated target (verified locally this phase).

## Security requirements

Staging creds only in gitignored env/secret manager; scripts refuse when
staging host equals production host; no production data copied to staging
(synthetic fixtures only); RLS/grants untouched; no prod migrations;
backups gitignored with SHA-256 sidecars; no secrets in logs/reports.

## External access required

Operator Supabase account: create staging project (free tier suffices
for verification; note free tier has **no daily backups** — manual dumps
via `scripts/supabase_backup_staging.ps1` are the staging backup method
until/unless a paid plan is approved). No purchases made or requested by
automation.

## Implementation plan (executed where possible today)

1. ✅ Scripts (`scripts/supabase_staging_check.ps1`,
   `supabase_pooler_verify.ps1`, `supabase_backup_staging.ps1`,
   `supabase_backup_verify.ps1`, `supabase_restore_verify.ps1`,
   `supabase_financial_integrity_check.ps1` +
   `supabase_financial_check.py`) — production-host guards, no secret
   output, meaningful exit codes; verified end-to-end against disposable
   PostgreSQL.
2. ✅ Connection-mode decision documented (pooler verification doc).
3. ✅ Migration chain verified on disposable PG (up/down/up).
4. ⏳ Operator: create staging project → fill `.env.staging` →
   run `supabase_staging_check.ps1` → `alembic upgrade head` (staging
   env) → `supabase_pooler_verify.ps1` → backup/restore rehearsal.
5. ⏳ Production migration only after staging verification + backup +
   explicit approval (unchanged gate).
