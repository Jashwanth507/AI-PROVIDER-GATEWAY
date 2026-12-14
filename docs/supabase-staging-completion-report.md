# Supabase Staging Completion Report

Date: 2026-12-14

**Final classification: SUPABASE STAGING NOT READY** (option 1 of 5) —
because no dedicated staging project exists or is accessible from this
environment. All preparatory engineering that does not require Supabase
account access is complete and verified; the remaining steps are
operator dashboard actions with exact instructions below.

## What was completed

- **Audit** (`docs/supabase-staging-audit.md`): architecture, config,
  migration state (prod `d1777fae1e0b`, local head `8f3d2a5b7c9e`),
  required connection modes per official Supabase docs.
- **Connection-mode decision** (`docs/supabase-pooler-verification.md`):
  runtime = session-mode shared pooler (matches current production
  shape) or direct; migrations/`pg_dump` = direct; `prepare_threshold=0`
  retained (required for transaction mode, safe everywhere).
- **Scripts** (`scripts/supabase_*.ps1` + `supabase_financial_check.py`):
  staging check, pooler verify, backup, backup verify, isolated restore,
  financial integrity — all with production-host guards, no secret output,
  meaningful exit codes. **Verified end-to-end against disposable
  PostgreSQL**: connectivity check, backup (42 KB + SHA-256), verify,
  restore into `gateway_restore_test`, financial integrity all PASS;
  concurrency suite 11/11 + pool-exhaustion via `supabase_pooler_verify.ps1`.
- **Migrations**: verified empty→head (incl. payments `7c1a9e2b4d6f` and
  spend-cap/webhook `8f3d2a5b7c9e`) and downgrade/upgrade on disposable
  PG 16.2. See `docs/supabase-staging-migration-verification.md` content
  in `docs/pre-hosting-staging-migration-report.md` (updated by this run).
- **Backup/restore runbook** (`docs/supabase-backup-restore-runbook.md`)
  and disposable restore evidence
  (`docs/supabase-restore-verification-report.md`).
- **Regression**: full suite **392 passed, 0 failed, 4 skipped** with
  disposable PostgreSQL configured.

## What remains (operator, exact steps)

1. Supabase Dashboard → create staging project (free tier is sufficient
   to verify; note free tier has **no automatic daily backups** — use
   `scripts/supabase_backup_staging.ps1` logical dumps; PITR/daily
   backups need a paid plan, approval required before purchase).
   Suggested region: `ap-northeast-1` (matches existing production
   pooler geography; staging choice only).
2. Connect dialog → copy **session-pooler** and **direct** strings into
   gitignored `.env.staging` (`STAGING_DB_*`); run
   `scripts/supabase_staging_check.ps1`.
3. `alembic upgrade head` against staging (direct string), then
   `scripts/supabase_pooler_verify.ps1` (session-pooler string).
4. Dashboard → Database → Backups: record plan/retention; create backup;
   restore to a **new** project; run
   `scripts/supabase_financial_integrity_check.ps1` against it; record
   timestamps/durations in the restore verification report.
5. Staging smoke via the app pointed at staging (health, login, models,
   one synthetic wallet flow — no production data copied).

## Production gates unchanged

Production migration (`7c1a9e2b4d6f` + `8f3d2a5b7c9e`), backup
confirmation, and any production connectivity/load work remain blocked
pending staging verification above + explicit approval. Production was
not modified in this task (read-only revision/settings snapshot only).
