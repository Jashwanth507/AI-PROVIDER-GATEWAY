# Wallet and Billing

Prepaid, tenant-scoped wallet for the AI Provider Gateway. Money is always
`Decimal` / PostgreSQL `NUMERIC(18, 6)` (INR, 6 decimal places). Floats are never
used.

## Balances

`wallets` has one row per tenant:

| Field | Meaning |
|---|---|
| `balance` | Total credited funds |
| `reserved_balance` | Funds held for in-flight requests |
| available | `balance - reserved_balance` (computed, never stored) |
| `currency` | `INR` |
| `status` | `active`, `suspended`, `closed` |

Database checks enforce `balance >= 0`, `reserved_balance >= 0` and
`reserved_balance <= balance`, so available funds can never go negative. New
tenants get a wallet with zero balance; there are no free credits.

## Developer pricing

`model_prices` stores versioned, developer-facing prices **per million
tokens**:

- `input_price_per_million`, `output_price_per_million`, `currency`
- `provider_input_cost_per_million`, `provider_output_cost_per_million`
  (what the upstream costs *us*; deliberately separate from the developer price)
- `version`, `effective_from`, `effective_to`, `is_active`

Creating a price closes the previous active version and inserts the next one.
The exact `pricing_version` used by a request is stored on the request/usage
rows, so historical bills remain reproducible.

`NULL` price means **unknown**, never free. A request for a model without an
active price is rejected (`503 pricing_not_configured`) before any provider call.

Configure prices only through the super-admin endpoint:

```http
POST /admin/pricing
Authorization: Bearer <super-admin JWT>

{"model_id":"<uuid>","input_price_per_million":"10","output_price_per_million":"30"}
```

## Request lifecycle

1. Authenticate the developer API key and resolve the tenant from the database.
2. Resolve the model/provider and its active price.
3. Estimate input tokens conservatively (`chars / 3` + per-message overhead).
4. Apply the output limit (`max_completion_tokens` or the configured default).
5. Reserve: `(est_input × input_price + max_output × output_price) / 1e6 × 1.20`.
6. Lock the wallet row (`SELECT FOR UPDATE`), check available funds, increase
   `reserved_balance`, write a `reservation` ledger row, commit.
7. Call the provider (no database transaction is held during this).
8. Settle on authoritative usage, or release/reconcile. Wallet, ledger,
   request and usage rows commit in **one** transaction.

Reservation keys are `reserve:<gateway_request_id>`; the ledger's unique
`(tenant_id, idempotency_key)` makes retries idempotent.

## Settlement

With authoritative usage:

```
input_charge  = input_tokens  × input_price  / 1,000,000
output_charge = output_tokens × output_price / 1,000,000
total_charge  = input_charge + output_charge
```

Each component is quantized to 6 dp (`ROUND_HALF_UP`). Settlement locks the
wallet, reduces `balance` and `reserved_balance` by the charge, writes a
`settlement` row, releases the unused hold as a `release` row, and marks the
reservation completed. Charges never exceed the reservation: an overage is
marked `reconciliation_required` instead of overdrawing the wallet.

## Streaming vs non-streaming

- Both paths reserve before invoking the provider.
- Non-streaming settles right after the response.
- Streaming settles in the SSE generator's `finally` block, using an
  **independent short-lived session**. `[DONE]` is only emitted after that
  finalization. Client disconnects close the upstream stream and mark the
  request `interrupted`.
- If the final usage chunk is missing, the stream is marked
  `reconciliation_required` and the hold is kept; no usage or charge is
  fabricated.

## HTTP errors

| Status | Code | Meaning |
|---|---|---|
| 402 | `insufficient_balance` | Available funds below the required reservation |
| 402 | `wallet_not_found` | Tenant has no wallet |
| 503 | `pricing_not_configured` | No active developer price for the model |

## Interrupted streams and reconciliation

`api_requests.billing_status` values: `reserved`, `settled`, `released`,
`reconciliation_required`. A timeout, disconnect, missing-usage stream or
failed settlement commit keeps the reservation held and the request in
`reconciliation_required`. Super-admins can list these:

```http
GET /admin/billing/reconciliation?limit=50&offset=0
Authorization: Bearer <super-admin JWT>
```

Each pending request exposes one detail endpoint and three actions:

```http
GET  /admin/billing/reconciliation/{gateway_request_id}
POST /admin/billing/reconciliation/{gateway_request_id}/settle
POST /admin/billing/reconciliation/{gateway_request_id}/release
POST /admin/billing/reconciliation/{gateway_request_id}/keep-pending
```

Inspection returns the request, wallet reservation, trusted usage row, existing
`settle:`/`release:` ledger entries, recalculated charge, blockers and the audit
history. It never returns API keys, JWTs, provider credentials or headers.

### Settlement rules

Administrators never type token counts. `settle` requires:

- `reason` (mandatory) and `confirm: true`;
- `expected_usage_record_id` — the exact pre-existing `usage_records` row the
  admin intends to use, preventing a race where usage changes between inspect
  and settle.

The service then verifies the usage row against the request: tenant, API key,
provider, model, upstream request ID (when present), currency, token counts and
the historical `pricing_version`. The charge is recalculated with the existing
Decimal pricing service and must not exceed the original reservation. The
wallet, usage costs, request billing fields and audit entry commit atomically.
A usage row without costs is settled from its tokens; token counts are never
accepted from the API. Missing usage, missing historical price, identity
mismatch or an over-reservation charge is rejected with `409` and no financial
change. A request that already has a committed settlement ledger is finalized
without a second charge (idempotent retry after an ambiguous commit).

Settlement requires the usage row to carry catalogue model/provider identity and
the historical `pricing_version`. The streaming path persists these fields.
Legacy usage rows that lack a catalogue `model_id` cannot be priced safely and
are refused; such requests stay `reconciliation_required` for manual review
rather than being charged on a guess.

### Release rules

`release` requires `reason`, `evidence` (mandatory) and `confirm: true`, and is
allowed only when objective metadata proves the request was never billable:

- no usage record and no upstream request ID;
- `stream_status` is `null` or `failed` (not `completed`/`interrupted`);
- `status_code` is not a 2xx success;
- a whitelisted deterministic provider rejection `error_type`;
- no settlement/charge fields and a still-outstanding reservation.

Timeouts, missing usage alone, interrupted streams and 2xx responses are **not**
release evidence; they stay pending. A missing usage row means “unknown”, never
“free”.

### Keep pending

`keep-pending` records a mandatory reason and optional note and changes no
financial state: status stays `reconciliation_required`, the reservation and
all ledger rows are preserved. It is the safe default when evidence is
incomplete.

Every successful action appends an audit entry to
`api_requests.routing_metadata.reconciliation_actions` with the gateway request
ID, admin id/email, action, reason, evidence/note, previous and resulting
status, UTC timestamp and ledger/usage references. Existing routing metadata is
preserved. Ledger rows are never deleted.

Reconciliation failures are sanitized:

| Status | Code | Meaning |
|---|---|---|
| 404 | `request_not_found` | No request with that gateway request ID |
| 409 | `ambiguous_request_id` | Multiple request rows share the ID; action refused |
| 409 | `not_reconcilable` | Request is not `reconciliation_required` |
| 409 | `usage_not_available` | No trusted usage row exists |
| 409 | `usage_verification_failed` | Usage/request/price identity mismatch |
| 409 | `pricing_not_available` | Exact historical price version missing |
| 409 | `charge_exceeds_reservation` | Charge is above the authorized hold |
| 409 | `release_evidence_insufficient` | Objective non-billable evidence absent |
| 503 | `reconciliation_commit_failed` | Final commit failed; state preserved for retry |

## Idempotency and duplicate protection

- Ledger: unique `(tenant_id, idempotency_key)` for
  `reserve:`, `settle:`, `release:`, `credit:` and `adjust:` operations.
- Usage: unique index on `usage_records.request_id` (one row per gateway request).
- Duplicate calls return the existing result; concurrent attempts are serialized
  by the wallet row lock and the ledger unique constraint.

## Endpoints

Developer (API key; tenant taken from the key):

- `GET /v1/wallet` – balance, reserved, available, currency, status
- `GET /v1/wallet/transactions?limit&offset` – own ledger history

Super-admin (JWT; `super_admin` role):

- `GET /admin/wallets/{tenant_id}`
- `POST /admin/wallets/{tenant_id}/credits`
- `POST /admin/wallets/{tenant_id}/adjustments`
- `POST /admin/pricing`, `GET /admin/pricing/{model_id}`
- `GET /admin/billing/reconciliation?limit&offset`
- `GET /admin/billing/reconciliation/{gateway_request_id}`
- `POST /admin/billing/reconciliation/{gateway_request_id}/settle`
- `POST /admin/billing/reconciliation/{gateway_request_id}/release`
- `POST /admin/billing/reconciliation/{gateway_request_id}/keep-pending`

No public top-up or fake payment processing exists.

## Security and tenant isolation

- Tenant identity comes only from the authenticated API key or the admin JWT.
- Client-supplied tenant IDs and amounts are never trusted (unsupported fields
  are rejected).
- Developer keys cannot credit wallets, change prices or reconcile.
- The backend connects as a `BYPASSRLS` role, so application-level scoping is
  primary; RLS remains defense in depth.
- API keys, JWT secrets and provider keys are never logged or returned.

## Settlement atomicity and recovery

Wallet settlement supports `commit=False`. The non-streaming path and the
streaming finalizer both use it so that the wallet/ledger change, the
`api_requests` fields and the `usage_records` costs commit in a single database
transaction. If that commit fails, everything rolls back, the request is left
`reconciliation_required` with its reservation intact, and the failure is
logged; no partial charge is possible.

If a commit is ambiguous, reconciliation opens a **fresh** session, inspects the
`settle:` / `release:` ledger keys first, and only then decides:

- a committed ledger plus a missing request update is finalized idempotently
  without a second financial operation;
- an absent ledger and an intact reservation stay pending for a later retry;
- an uncertain state is never “recovered” by guessing or by creating new ledger
  rows.

Recovery writes a `recovery_after_commit_failure` audit entry when it leaves the
request pending. Streaming finalization still uses its own independent
short-lived session; `[DONE]` is emitted only after it completes.

## PostgreSQL concurrency

Row locking only takes effect on PostgreSQL. Tests in
`tests/integration/test_wallet_concurrency.py` require a **disposable**
database:

```powershell
$env:WALLET_TEST_DATABASE_URL = "postgresql+psycopg://user:pass@host:5432/gateway_test"
python -m pytest tests/integration/test_wallet_concurrency.py -m integration -s
```

The test refuses to run if the database name does not contain `test`, if the
URL string matches the application's configured database, or if its parsed
(host, port, database) identity equals the application's — password/query
formatting differences cannot disguise the same database. The guard prints the
redacted identity (host/port/database only, never credentials) before running.
The module fixture drops and recreates the schema **inside that disposable
database only**; never point it at production Supabase.

Simplest local setup with Docker (any recent PostgreSQL works):

```powershell
docker run --name gateway-pg-test -e POSTGRES_PASSWORD=testpw `
  -e POSTGRES_DB=gateway_wallet_test -p 55432:5432 -d postgres:16
$env:WALLET_TEST_DATABASE_URL = "postgresql+psycopg://postgres:testpw@127.0.0.1:55432/gateway_wallet_test"
python -m pytest tests/integration/test_wallet_concurrency.py -m integration -s
docker rm -f gateway-pg-test
```

**Verified 2026-12-14 on PostgreSQL 16.2** (embedded disposable instance,
`gateway_wallet_test` on loopback): all 11 tests pass, 10 consecutive runs.
Coverage: two ₹60 reservations on ₹100 (exactly one wins); six ₹30
reservations (exactly three succeed, never overspends); duplicate concurrent
settlement (one charge, one settlement + remainder release); release vs
settlement race (exactly one terminal outcome); concurrent credits (no lost
updates, duplicate operation credits once); concurrent duplicate admin
reconciliation settle/release (one ledger effect, one audit entry); concurrent
`keep_pending` audit appends (no entry lost or overwritten); explicit rollback
reservation intact; two-tenant isolation under simultaneous load. Full suite
with the disposable database configured: **314 passed, 4 skipped** (live and
Supabase opt-ins only).

Two production-code fixes came out of this verification:

- `reconciliation._load_request(lock=True)` uses `populate_existing` so the
  `SELECT ... FOR UPDATE` refreshes a possibly stale identity-mapped request
  (the app session factory uses `expire_on_commit=False`). Without it, a
  settlement racing a `keep_pending` could overwrite the concurrent audit
  entry in `routing_metadata`.
- `wallet.credit()`/`adjust()` recover from a concurrent duplicate
  `IntegrityError` by returning the existing ledger row, matching
  `reserve()`/`settle()`/`release()` — a racing duplicate previously surfaced
  as a raw unique-violation.

Remaining limitation: the reconciliation audit trail is still a JSON list
appended under the request row lock (correct and loss-free under concurrency
as verified above), but it is append-only by application convention only, not
by database constraint. A dedicated immutable audit table is a possible future
hardening; it is not required for correctness today and no migration has been
applied for it.
