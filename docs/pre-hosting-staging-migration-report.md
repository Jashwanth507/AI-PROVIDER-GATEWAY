# Pre-Hosting Staging Migration Report

Date: 2026-12-14 · Database: disposable PostgreSQL 16.2 (embedded
pgserver), **not** Supabase staging (no staging project/access exists in
this environment), **not** production.

## Heads and revisions

- Local Alembic heads: `8f3d2a5b7c9e (head)`
  - `d1777fae1e0b` wallet billing (previous head)
  - `7c1a9e2b4d6f` payments + webhook events (Production Readiness phase)
  - `8f3d2a5b7c9e` spend caps + IP allowlist + tenant webhooks (this phase)
- Production revision (read-only check): `d1777fae1e0b` — neither new
  migration has been applied there. **Blocked pending explicit approval.**

## Disposable verification actually performed

1. Created Supabase client roles (`anon`, `authenticated`, `service_role`)
   on the disposable instance — required by the pre-existing hardening
   migration `c036665f1f41` (it REVOKEs from those roles; without them a
   vanilla-PostgreSQL upgrade fails at that step — pre-existing behavior,
   reproduced and diagnosed this phase).
2. `alembic upgrade head` from empty: **PASS** — 14 tables after previous
   head verified earlier; after `8f3d2a5b7c9e`: spend-cap columns and
   `tenant_webhooks`/`webhook_deliveries` present (inspected via SQLAlchemy
   reflection: tables present, `daily_spend_cap`/`monthly_spend_cap`/
   `allowed_ips` columns present).
3. `alembic downgrade -1` → revision `7c1a9e2b4d6f`, payments tables
   dropped, spend columns removed; `alembic upgrade head` → `8f3d2a5b7c9e
   (head)`. **Reversibility VERIFIED** on disposable.
4. Full regression + wallet concurrency (11 tests) green against the same
   disposable instance after migration.

## Compatibility notes

- All new additions are nullable columns / new tables: upgrade preserves
  existing rows; downgrade drops only the new structures.
- Wallet ledger compatibility: no ledger table changes; payment credits
  use the existing `credit()` path with payment idempotency keys.
- Rollback implication for production later: downgrading past
  `7c1a9e2b4d6f` deletes payment history — only downgrade before any
  production payments exist, with a verified backup (§ rollback procedure
  in `docs/step-11-reliability-monitoring.md` §14).

## Status

- Disposable migration verification: **VERIFIED**
- Supabase staging migration: **BLOCKED — no staging project/access**
  (operator instructions in `docs/pre-hosting-operator-guide.md`)
- Production migration: **BLOCKED — APPROVAL REQUIRED** (backup confirmed
  + staging verified + explicit approval, per go-live gates)
