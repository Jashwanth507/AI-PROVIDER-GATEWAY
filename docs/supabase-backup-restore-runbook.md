# Supabase Backup & Restore Runbook

Date: 2026-12-14 · Production backup status: **UNVERIFIED** (see §1).
Disposable drill evidence: `docs/supabase-restore-verification-report.md`.

## 1. Backup availability (verify in dashboard first)

Supabase Dashboard → Database → Backups (per official docs fetched
2026-12-14):

- Daily **physical** backups: Pro (7-day retention) / Team (14d) /
  Enterprise (30d). **Free tier: no automatic daily backups** — use
  logical exports (`scripts/supabase_backup_staging.ps1` pattern or
  Supabase CLI `db dump`).
- PITR: paid add-on on Pro+ (≈$100/mo for 7d, $200/mo 14d, $400/mo 28d) —
  **do not enable without explicit approval**.
- Daily backups exclude custom-role passwords (reset them after restore)
  and Storage object files (metadata only in DB).
- Programmatic listing: Management API
  `GET /v1/projects/{ref}/database/backups` with an access token from
  Dashboard → Account → Access Tokens (operator-held, never in chat).

Record here once confirmed: plan ____ · retention ____ days ·
latest backup timestamp ____ · PITR enabled? ____

## 2. Identifying and selecting a backup

Dashboard → Database → Backups → Scheduled: pick the closest backup at
or before the desired restore point. Physical backups require PG
≥15.8.1.079 (production is 17.12 ✓).

## 3. Restore into a NEW project (preferred isolation path)

Dashboard → Database → Backups → Restore → **Restore to a new project**
(never to the source, never to production). Provision that project's
secrets separately (DB password reset breaks old connections — expected),
recreate custom-role passwords, re-apply RLS/grants expectations from
`docs/live-provider-and-supabase-verification.md` §B, restore Storage
objects separately if any exist (this platform stores no files in
Supabase Storage — DB-only data), set app env to the restored project,
run §6 checks.

## 4. Logical backup/restore (staging scripts)

- Backup: `scripts/supabase_backup_staging.ps1` (pg_dump via direct/session
  string → `backups/staging-<ts>.sql` + `.sha256` + manifest; backups/
  is gitignored). Prefer direct connection for pg_dump per Supabase docs.
- Verify: `scripts/supabase_backup_verify.ps1 -BackupFile <dump>`.
- Restore: `scripts/supabase_restore_verify.ps1 -BackupFile <dump>
  -TargetDatabase <name-containing-test>` (drops existing target only
  with explicit `-Force`; refuses target == source or non-test names).
- Integrity: `scripts/supabase_financial_integrity_check.ps1
  -TargetDatabase <name>` (wallets, idempotency uniqueness, orphan
  settlements, ledger-vs-projection per wallet, payment order uniqueness,
  alembic revision).

## 5. Recovery objectives (proposed — NOT approved/measured)

- **RPO**: daily physical backup ⇒ up to 24h data loss (Free/manual:
  last export). PITR (if purchased) ⇒ ~2 min WAL granularity per docs.
- **RTO**: new-project restore duration is data-size dependent (observed
  only on disposable drills so far). Measure during the first real
  rehearsal and record here; do not quote invented values.

## 6. Post-restore verification checklist

Connectivity + `alembic current`; table/FK/unique/index presence;
wallet balances ≥ 0 and reserved ≤ balance; ledger sums =
wallet projections; no duplicate idempotency keys; settlements all have
reservations; payments unique order ids; webhook event ids unique;
api_requests/usage counts; reconciliation rows present; app
`/health/ready` + login + models list smoke. (Automated subset:
`supabase_financial_integrity_check.ps1`; drillscream evidence in the
restore verification report.)

## 7. Ownership & approvals

Backup ownership: Supabase project owner (operator). Restore approval:
project owner. Production restore/migration: explicit approval gates in
`docs/final-production-go-live-report.md` §15–16. Never delete backups
until a restore from them is verified.
