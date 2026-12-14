# Database Architecture

Multi-Provider AI API Gateway — Supabase PostgreSQL schema.

## 1. Overview

The schema is implemented with SQLAlchemy 2.0 declarative models
(`backend/app/models/`) and versioned with Alembic. It covers ten tables split
into four concerns:

| Concern | Tables |
|---|---|
| Tenancy & access | `tenants`, `users`, `api_keys` |
| Provider catalogue | `providers`, `models`, `routing_rules` |
| Money | `wallets`, `transactions` |
| Metering & monitoring | `usage_records`, `api_requests` |

Design principles:

- **Tenant ownership is explicit.** Every tenant-owned row has a `tenant_id`
  foreign key. Global catalogue data (`providers`, `models`) does not.
- **The database enforces financial invariants**, not just the application.
- **Money is exact.** `NUMERIC`, never `FLOAT`.
- **History is preserved.** Financial rows use `RESTRICT` foreign keys and are
  never cascade-deleted.
- **No secrets in the database.** API keys are stored hashed; provider
  credentials belong in environment variables or a secret manager.

## 2. Entity relationships

```
tenants 1 ──── * users
        1 ──── * api_keys
        1 ──── 1 wallets 1 ──── * transactions
        1 ──── * routing_rules
        1 ──── * usage_records
        1 ──── * api_requests

providers 1 ──── * models 1 ──── * routing_rules
api_keys  1 ──── * usage_records
api_keys  1 ──── * api_requests
models    1 ──── * usage_records
providers 1 ──── * usage_records
```

All foreign keys use `ON DELETE RESTRICT`: a tenant, provider, key or model
with dependent rows cannot be deleted, which protects the ledger and audit
trail. Tenant lifecycle is managed through `tenants.status`, not deletion.

## 3. Tables

### `tenants`

`id` (UUID PK), `name`, `slug` (unique index), `status`
(`active`/`suspended`/`closed`), `created_at`, `updated_at`.

### `users`

`id`, `tenant_id` → `tenants`, `email`, `full_name`, `role`
(`super_admin`/`tenant_admin`/`developer`), `status`
(`active`/`invited`/`disabled`), timestamps.

- `UNIQUE (tenant_id, email)` — the same email may exist in different tenants.
- Index on `(tenant_id, status)`.
- Public admin registration is deliberately out of scope.

### `api_keys`

`id`, `tenant_id`, `name`, `key_prefix`, `key_hash` (unique), `last_used_at`,
`expires_at`, `is_active`, `created_at`.

- Keys are generated with `secrets.token_urlsafe(32)`.
- Only the SHA-256 hash and a short display prefix are stored. The plaintext is
  returned once at creation and never persisted, logged or exposed again.
- `CHECK (length(key_hash) = 64)`.
- Index on `(tenant_id, is_active)` and `key_prefix`.

### `providers`

`id`, `name` (unique), `provider_type` (adapter identifier), `base_url`,
`status`, `priority`, `timeout_seconds`, timestamps.

- `CHECK priority >= 0`, `CHECK timeout_seconds > 0`.
- Index on `(status, priority)`.
- Holds no credentials. The Top Billing adapter will read its configuration
  from the environment once the official API contract is available.

### `models`

`id`, `provider_id` → `providers`, `model_name`, `display_name`, `input_price`,
`output_price`, `context_window`, `supports_streaming`, `is_active`,
timestamps.

- `UNIQUE (provider_id, model_name)`.
- Prices are `NUMERIC(18, 8)` with non-negative checks.
- `CHECK context_window > 0`.

### `routing_rules`

`id`, `tenant_id`, `model_id`, `provider_id`, `routing_strategy`
(`explicit`/`priority`/`cheapest`/`fallback`), `priority`, `is_active`,
`created_at`.

- `UNIQUE (tenant_id, model_id, provider_id)`.
- Index on `(tenant_id, model_id, is_active)`.
- Routing *logic* is a later step; this table only stores the preferences.

### `wallets`

`id`, `tenant_id` (unique), `balance`, `reserved_balance`, `currency` (`INR`),
`status`, timestamps.

- `balance` and `reserved_balance` are `NUMERIC(18, 6)`.
- `CHECK balance >= 0`, `CHECK reserved_balance >= 0`,
  `CHECK reserved_balance <= balance`.
- Available funds are `balance - reserved_balance`, which the checks keep
  non-negative.
- `UNIQUE (tenant_id)` enforces one wallet per tenant initially.

### `transactions`

`id`, `tenant_id`, `wallet_id`, `transaction_type`
(`credit`/`debit`/`reservation`/`settlement`/`refund`/`release`), `amount`,
`balance_before`, `balance_after`, `status`, `reference_id`,
`idempotency_key`, `description`, `created_at`.

- `UNIQUE (tenant_id, idempotency_key)` is the anti-double-charge guarantee.
- `CHECK amount > 0`, `CHECK balance_before >= 0`,
  `CHECK balance_after >= 0`.
- Indexes on `(wallet_id, created_at)`, `(tenant_id, created_at)` and
  `reference_id`.
- The ledger is append-only by design. Balance changes always produce a row.

### `usage_records`

`id`, `tenant_id`, `api_key_id`, `provider_id`, `model_id`, `request_id`,
`input_tokens`, `output_tokens`, `total_tokens`, `input_cost`, `output_cost`,
`total_cost`, `created_at`.

- `CHECK total_tokens = input_tokens + output_tokens`.
- Token and cost checks are non-negative.
- Costs are `NUMERIC(18, 6)`.
- Token counts will come from real provider responses, never estimates
  presented as facts.

### `api_requests`

`id`, `tenant_id`, `api_key_id`, `request_id`, `model_name`, `provider_name`,
`status_code`, `latency_ms`, `error_type`, `created_at`.

- `CHECK status_code BETWEEN 100 AND 599`, `CHECK latency_ms >= 0`.
- Indexes on `(tenant_id, created_at)` and `request_id`.
- Stores no prompts, responses, API keys or passwords.

## 4. Financial integrity

The schema is built so the future billing service can be correct:

1. **Atomic updates.** Wallet rows are the single mutable money state. Billing
   operations must `SELECT ... FOR UPDATE` the wallet inside one transaction,
   change `balance`/`reserved_balance`, and insert the matching ledger row.
2. **Idempotency.** `(tenant_id, idempotency_key)` makes retries no-ops at the
   database level.
3. **Reservation/settlement.** `reserved_balance` supports hold → settle →
   refund/release without overdrawing.
4. **No negative money.** Check constraints reject negative balances and
   reservations larger than the balance.
5. **Auditability.** `balance_before`/`balance_after` on every ledger row allow
   reconciliation: the wallet balance must always equal the last ledger state
   and be explainable as the sum of ledger movements.
6. **No destructive deletes.** `RESTRICT` foreign keys keep financial history
   intact.

The billing service itself is intentionally not part of this step.

## 5. Tenant isolation and RLS

Application-level authorization is the primary mechanism: the authenticated
tenant is derived from the API key and every query must filter by `tenant_id`.

As defense in depth, `backend/sql/rls_policies.sql` prepares PostgreSQL Row
Level Security policies for every tenant-owned table. They are **not** applied
by Alembic. The intended flow:

1. Authenticate the API key and resolve the tenant.
2. At the start of the request transaction:
   `SELECT set_config('app.tenant_id', '<uuid>', true);`
   (`set_tenant_context()` in `app/db/tenant.py`).
3. Policies compare `tenant_id` with `app_current_tenant_id()`.

With no tenant context the function returns `NULL` and every policy denies
access; there is no permissive fallback. Notes:

- Table owners and superusers bypass RLS unless `FORCE ROW LEVEL SECURITY` is
  used. The gateway's service connection is a trusted role; the policies
  protect other roles (e.g. Supabase `anon`/`authenticated`).
- Supabase Auth is not assumed. If adopted later, the helper function can be
  based on `auth.uid()`.
- Service-role credentials must never reach the frontend.

## 6. Migrations

Alembic lives in `backend/alembic/`. Migrations create all ten tables,
indexes, foreign keys and check constraints, then harden client-role
privileges and add authentication columns. They have also been applied and
reversed against a disposable SQLite database as a portability check.

Commands (from `backend/`):

```powershell
python -m alembic upgrade head
python -m alembic revision --autogenerate -m "describe change"
python -m alembic downgrade -1
python -m alembic upgrade head --sql   # offline SQL review, no connection
```

Migrations have been applied to Supabase and the database is at head
(`af5503f71331` as of the authentication step).

## 7. Testing

- Schema/constraint tests use an isolated in-memory SQLite database with foreign
  keys enabled (`tests/conftest.py`). They never touch Supabase.
- Coverage includes tenant creation, user/tenant relationships, API key
  uniqueness and hashing, provider/model relationships, routing rules, wallet
  constraints, transaction idempotency, usage records, request logs and
  tenant-scoped queries.
- PostgreSQL integration tests (`tests/integration/`) are read-only and
  opt-in via `TEST_DATABASE_URL`; they are skipped otherwise.

SQLite is only a test double. Numeric values are therefore converted through
SQLite's floating-point storage in tests; production correctness relies on
PostgreSQL `NUMERIC`, which the migration emits.

## 8. Current status and limitations

- Schema, models, RLS policy file and migrations: complete.
- Supabase connection: **verified** with a live `SELECT 1`.
- Supabase migrations: **applied** through `af5503f71331`.
- RLS policies are prepared in `sql/rls_policies.sql` but not applied.
- Authentication and API key management: implemented.
- No wallet/billing/routing business logic yet.
