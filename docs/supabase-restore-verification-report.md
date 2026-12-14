# Supabase Restore Verification Report

Date: 2026-12-14 · Target class: **disposable PostgreSQL 16.2 only**
(no Supabase staging project exists in this environment — see
`docs/supabase-staging-audit.md`). This report is the script-level
rehearsal evidence; it is **not** a Supabase backup/restore verification.

## Rehearsal performed (2026-12-14, local disposable instance)

1. Seeded synthetic financial data (credit ₹100 → reserve ₹60 →
   settle ₹10; wallet balance ₹90, reserved ₹0; 4 ledger transactions,
   1 settlement, 1 usage row, 1 API request).
2. `scripts/supabase_backup_staging.ps1` → logical dump
   `staging-20261214-232818.sql` (42,434 bytes) + SHA-256 sidecar +
   manifest. **PASS**
3. `scripts/supabase_backup_verify.ps1` → checksum match + pg_dump
   sanity (CREATE TABLE present). **PASS**
4. `scripts/supabase_restore_verify.ps1 -TargetDatabase
   gateway_restore_test` → isolated target created (separate database on
   the same disposable server), dump restored with `ON_ERROR_STOP`.
   **PASS**
5. `scripts/supabase_financial_integrity_check.ps1 -TargetDatabase
   gateway_restore_test` → all checks PASS: wallets present, no negative
   balances or over-reservation, no duplicate idempotency keys, no
   orphaned settlements, ledger matches wallet projection per wallet,
   payment order ids unique (0 payments in seed), alembic revision
   `8f3d2a5b7c9e` present on restored DB.
6. Earlier drill (Step 11): identical flow with source-vs-restored
   aggregate equality verified.

## What this does and does not prove

Proves: the `pg_dump → isolated restore → financial integrity` procedure
and scripts work end-to-end, including migration-state carriage
(`alembic_version` is part of the dump). Does **not** prove: Supabase
managed daily backups, PITR, restore-to-new-project, pooler dump/restore
paths, or production RPO/RTO — no Supabase account access exists here.

## Genuine staging restore (pending operator)

Follow `docs/supabase-backup-restore-runbook.md`: confirm plan/retention
in Dashboard → Backups, take/identify a backup of the **staging**
project, restore to a **new** project (or logical dump into an isolated
staging-shaped database), then re-run this report's checks against that
target and record timestamps/durations here. Until that is executed,
production restore readiness remains **UNVERIFIED**.
