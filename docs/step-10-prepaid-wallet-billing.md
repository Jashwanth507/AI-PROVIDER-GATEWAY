# Step 10 — Prepaid Wallet, Credit Management, Reservation & Settlement

**STEP 10 — COMPLETED** · Date: 2026-12-14 · Alembic head (unchanged):
`d1777fae1e0b` · Production data/pricing/wallets modified: **none** ·
Live paid calls: **none** in this step (evidence carried from Steps 6–9).

Statuses: `VERIFIED` · `IMPLEMENTED BUT UNVERIFIED` · `FAILED` ·
`BLOCKED — APPROVAL REQUIRED` · `NOT CONFIGURED` · `NOT APPLICABLE`

## 1. Existing architecture (audit outcome)

The prepaid wallet already existed and was completed in place — no rebuild:

- **Wallets**: one per tenant (`wallets.tenant_id` unique), `Decimal`
  `NUMERIC(18,6)` balances, `balance` (total credited) −
  `reserved_balance` = available (computed, never stored), explicit
  `currency` (default INR), `status` (`active/suspended/closed`), timestamps.
  DB checks: `balance >= 0`, `reserved_balance >= 0`,
  `reserved_balance <= balance`, currency length 3.
- **Ledger**: immutable `transactions` with available-balance snapshots
  (`balance_before/after`), status, `reference_id`, unique
  `(tenant_id, idempotency_key)`, description/reason, timestamps.
  Types in use: `CREDIT`, `DEBIT`, `RESERVATION`, `SETTLEMENT`, `RELEASE`
  (reservation release incl. settlement remainders), `REFUND` reserved for
  future refund flows. Admin adjustments are recorded as CREDIT/DEBIT rows
  under `adjust:{operation_id}` keys.
- **Operations** (`app/services/wallet.py`): `reserve`, `settle` (charge +
  remainder release), `release`, `credit`, `adjust` — all wallet-row
  `SELECT … FOR UPDATE`, lock order wallet → request → usage, idempotency
  keys `reserve:/settle:/release:/credit:/adjust:{id}`, `commit=False`
  atomic variants for gateway one-transaction recording.
- **Pricing**: versioned `model_prices` (developer charge vs provider cost
  rates kept strictly separate; exact `pricing_version` persisted on
  requests/usage). Settlement invariant `charge <= reserved` enforced in
  the wallet service; overage fails safe to reconciliation.
- **Lifecycle**: reserve-before-provider (both modes), atomic settle with
  request+usage rows, streaming finalization in an independent session with
  disconnect-aware finalization (Step 6 fixes), recon-only release gates
  and audited admin reconciliation (Steps 6–9, live-verified).
- **Concurrency**: PostgreSQL row locking verified 11/11 on disposable
  PG 16.2 (reservations, duplicates, release-vs-settle, credits, rollback,
  tenant isolation).

Gaps found by this audit and fixed in Step 10 are listed in §18.

## 2. Wallet architecture (verified design)

- **Owner/scope**: exactly one wallet per billing tenant; tenant identity
  always derives from the authenticated API key (developer) or DB user
  record (admin) — never from client-supplied ids. Cross-tenant access is
  impossible through the API and rows are tenant-scoped in every query.
- **Balance derivation**: `wallets` is the transactional projection;
  `transactions` is the immutable source of every movement. Every balance
  change writes its ledger row in the same transaction as the projection
  update, with before/after available-balance snapshots, so the two cannot
  diverge (any failure rolls both back).
- **Money rules**: Python `Decimal` quantification to 6dp
  (`ROUND_HALF_UP`) everywhere; no floats for money anywhere in the wallet
  path; currency explicit on wallet, price version, request and usage rows
  (see currency guard in §4).
- **Totals**: `total_credited`/`total_debited` on wallet responses are
  derived by summing CREDIT/DEBIT ledger rows (no redundant counters to
  drift).

## 3. Database schema

Existing schema reused; **no migration was required or added** (head remains
`d1777fae1e0b`). Relevant structures:

- `wallets`: id, `tenant_id` UNIQUE FK, balance/reserved `NUMERIC(18,6)`,
  currency `VARCHAR(3)`, status enum-as-varchar + CHECK, timestamps,
  balance invariant CHECKs.
- `transactions`: id, `tenant_id`, `wallet_id` FK RESTRICT, type, amount
  `> 0`, before/after snapshots, status, `reference_id`,
  `idempotency_key` with `UNIQUE(tenant_id, idempotency_key)`, description,
  created_at. Indexes on wallet+time, tenant+time, reference_id.
- `model_prices`: versioned developer rates + provider cost rates per
  million tokens, currency, effective window, `UNIQUE(model_id, version)`.
- `api_requests` / `usage_records`: billing lifecycle fields as in Step 9;
  usage `UNIQUE(request_id)`; request↔reservation/settlement FKs.
- Actor identity on admin ledger rows is recorded in `description`
  (`Credit: <reason> [by <email> (<user_id>)]`) — a dedicated actor column
  would need a migration and was intentionally not introduced; the audit
  string is covered by tests. Transaction currency is the wallet's single
  currency (derived, not per-row stored).

## 4. Prepaid balance check & reservation policy

Flow for every paid request (non-streaming and streaming, all strategies —
explicit/cheapest/fallback cannot bypass it):

1. Authenticate API key → tenant/user from DB.
2. Resolve model/provider via catalogue + routing eligibility.
3. Resolve active developer price version; **no price → 503
   `pricing_not_configured`, provider never called**.
4. **Currency guard (added Step 10)**: price currency must equal wallet
   currency, else fail closed **503 `pricing_currency_mismatch`** before
   reserving or calling the provider.
5. Deterministic reservation: `(estimated_input × input_rate +
   max_output × output_rate) / 1e6 × 1.20` (Decimal, 6dp), where estimated
   input uses the documented conservative estimator (`chars/3` +
   per-message/base overhead — overestimates typical English) and output
   is capped by the request's enforced `max_completion_tokens`. There is
   deliberately no arbitrary per-request cap beyond the wallet check and
   provider-enforced output limits: the reservation is bounded by the
   request's own token/codec constraints.
6. Atomic reserve (below); insufficient → **402 `insufficient_balance`**,
   disabled wallet → **403 `wallet_inactive`** (both before any provider
   call, both recorded as rejected request rows). Only then is the
   provider invoked.

Estimator honesty: `chars/3` is an upper-bound heuristic for typical text,
not a proof for adversarial tokenizations (e.g. dense CJK). The safety net
is structural: provider output is hard-capped, and if verified actual
usage ever exceeds the reservation, settlement **cannot** debit beyond the
hold — the request goes to `reconciliation_required` with the hold intact
(no negative balance, no silent undercharge). See §7.

## 5. Reservation lifecycle

```mermaid
flowchart TD
    A[Authenticate API key] --> B[Resolve model/provider + price version]
    B --> C{Currency matches wallet?}
    C -- no --> X1[503 pricing_currency_mismatch<br/>no reservation, no provider call]
    C -- yes --> D[Estimate + compute reservation]
    D --> E[Lock wallet row FOR UPDATE<br/>check available >= reservation]
    E -- insufficient --> X2[402 insufficient_balance<br/>no provider call]
    E -- wallet not active --> X3[403 wallet_inactive<br/>no provider call]
    E --> F{Write RESERVATION ledger row<br/>reserved += amount (idempotent)}
    F --> G[Commit reservation]
    G --> H[Execute provider request]
    H --> I{Verified usage?}
    I -- yes --> J[Charge <= reserved?]
    J -- yes --> K[Settle atomically:<br/>SETTLEMENT + RELEASE remainder<br/>request/usage rows in one tx]
    J -- no --> L[reconciliation_required<br/>hold preserved, audited]
    I -- no --> M{Confirmed non-billable?<br/>gateway release policy}
    M -- yes --> N[RELEASE reservation]
    M -- no / ambiguous --> L
    K --> O[200 / SSE + DONE after commit]
    N --> P[Error response, wallet made whole]
    L --> Q[Admin reconciliation:<br/>settle / release / keep pending]
```

Reservation rules: wallet row locked first; available check inside the
lock; `reserved_balance += amount`; immutable `RESERVATION` row
(`reserve:{gateway_request_id}`, status `pending`); commit **before** any
provider call (no DB transaction held during provider execution).
Duplicate reserve for the same gateway id returns the existing row.

## 6. Settlement lifecycle

On verified provider usage: charge = reported tokens × **developer**
rates of the exact reserved price version (Decimal, 6dp ROUND_HALF_UP) —
provider cost rates are tracked separately and never substituted.
`wallet_service.settle(commit=False)` + request fields + usage costs +
audit commit in one transaction: wallet balance/reserved reduced by the
charge, remainder released (`RELEASE` row), reservation completed.
`[DONE]` (streaming) is emitted only after that commit succeeds.
Settlement is idempotent (`settle:{id}` checked before and recovered after
ambiguous commits via ledger inspection in a fresh session — never a
second charge). **Invariant: `settled_charge <= reserved_amount`.**

## 7. Release, refund and over-reservation behavior

- **Failure before execution / insufficient / inactive / currency
  mismatch**: no reservation is created (or, for routing/provider failures
  after reservation, the gateway release policy applies).
- **Confirmed non-billable provider failure** (deterministic rejection,
  no usage, no upstream acceptance): reservation released in full.
- **Ambiguous outcomes** (timeouts, disconnects, missing usage, commit
  failures): hold preserved as `reconciliation_required`; release only via
  audited admin reconciliation with objective evidence. Missing usage is
  never treated as zero/free.
- **Over-reservation** (actual charge > reserved): settlement refused,
  hold preserved, request flagged for reconciliation with calculated
  charge visible to admins — never silently undercharged, never negative.
- **REFUND** type exists in the enum for future explicit refund flows
  (e.g. confirmed provider chargebacks); ordinary reservation release uses
  `RELEASE`. No refund path is currently triggered automatically.

## 8. Idempotency

Keys: `reserve:`, `settle:`, `release:` (per gateway request),
`credit:{operation_id}`, `adjust:{operation_id}` (admin, tenant-scoped
unique). Pre-check + unique constraint + IntegrityError-recovery pattern
in every wallet operation (concurrent duplicates return the existing row
instead of erroring or double-applying). Usage rows unique per request;
settlement finalization never re-debits.

## 9. PostgreSQL concurrency protections

`SELECT … FOR UPDATE` on the wallet row (always first lock), then request,
then usage — one consistent order across gateway and reconciliation flows
(deadlock-free by construction). DB CHECKs make negative/over-reserved
balances impossible even under races. Verified on disposable PostgreSQL
16.2 (11 tests): competing ₹60 reservations on ₹100 (exactly one wins),
many-reservation bound, duplicate settlement charges once, settle-vs-
release single terminal outcome, concurrent credits lossless, rollback
intactness, tenant isolation — final balances always match ledger sums.

## 10. Pricing integration

Developer price = active `model_prices` version resolved at reservation
time; its `version` + `currency` are snapshotted onto the request and
usage rows, so later price changes never reprice history. Reconciliation
re-prices with the exact historical version (`get_price_version`).
Provider cost rates (`provider_*_cost_per_million`) are recorded
separately on usage rows (Step 9) and used only for margin analytics.

## 11. Token metering integration

Charges derive exclusively from provider-reported usage (non-streaming
response usage; streaming final usage chunk). Estimates are reservation
inputs only. Cached tokens are normalized (`ProviderUsage.cached_tokens`)
but not persisted or billed separately — see Step 9 limitations.

## 12. API endpoints

Developer (API-key auth, own tenant only):

- `GET /v1/wallet` — balance, reserved, available, **totals**, currency, status
- `GET /v1/wallet/transactions?limit&offset` — own ledger (paginated)
- `GET /v1/wallet/reservations?limit&offset` — **new Step 10**: own `RESERVATION` ledger rows

Super-admin (JWT `super_admin`):

- `GET /admin/wallets?limit&offset` — **new Step 10**: wallet list
- `GET /admin/wallets/{tenant_id}` — wallet detail (existing path keyed by tenant, adapted to the existing architecture)
- `GET /admin/wallets/{tenant_id}/transactions` — **new Step 10**: tenant ledger (paginated)
- `POST /admin/wallets/{tenant_id}/credits` — idempotent credit (reason + operation_id mandatory, actor recorded)
- `POST /admin/wallets/{tenant_id}/adjustments` — idempotent ± adjustment (reason + operation_id mandatory, actor recorded, insufficient-balance and inactive-wallet both clean 409s)
- `POST /admin/pricing`, `GET /admin/pricing/{model_id}` — versioned prices
- `GET /admin/billing/reconciliation[...]` — reconciliation queue/detail/actions (Steps 6–9)

Unauthenticated → 401; non-super-admin JWT → 403; API keys cannot use
admin endpoints; developer endpoints always resolve the tenant from the
key. **VERIFIED**.

## 13. Payment integration status

**NOT CONFIGURED / NOT APPLICABLE.** No payment provider integration
exists: there is no public top-up endpoint, no webhook handling, and no
`PAYMENT_CREDIT` transaction type. Nothing is simulated and no fake
payment records are created. Real top-ups require a future verified
payment integration (server-side status/amount/currency/ownership checks,
signature-verified idempotent webhooks, payment references) — tracked as a
later step. Administrative credits are a separate, audited internal
mechanism and are never presented as customer payments.

## 14. Security and authorization

Super-admin-only mutations; tenant isolation by construction (tenancy from
DB records); no client-supplied tenant/balance fields accepted (extra
fields rejected by schemas); Decimal money only; disabled wallets cannot
reserve, settle or be credited (409/403 fail-closed); ledger rows are
append-only through the service layer (no update/delete endpoints exist);
admin actor+reason recorded on every credit/adjustment; no secrets in
responses or logs. **VERIFIED**.

## 15. Tests and results (2026-12-14, Python 3.12 venv)

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Wallet API + gateway chat + wallet service targeted | 68 | 0 | 0 |
| PostgreSQL wallet concurrency (disposable PG 16.2) | 11 | 0 | 0 |
| Full backend suite (disposable PG configured) | **347** | 0 | 4 |

New Step 10 tests: wallet id + credited/debited totals, own-reservations
endpoint, admin wallet list + ledger endpoints (403 for developers),
actor recorded on credits, suspended-wallet adjustment 409, gateway
suspended-wallet 403 `wallet_inactive` with **zero upstream requests**,
gateway pricing-currency mismatch 503 with **zero upstream requests**.
Pre-existing coverage retained: creation/zero-balance, credit/debit,
history, insufficient balance, duplicate credit/adjustment, settlement
rounding/currency, over-reservation, missing-usage, timeout, disconnect,
commit-failure recovery, fallback idempotency, reconciliation, and the
11 PostgreSQL concurrency scenarios. Full-suite skips: 2 live opt-ins,
2 Supabase opt-ins.

## 16. Migration details

**None.** No schema change was required: every Step 10 requirement maps to
existing columns/constraints. Alembic head remains `d1777fae1e0b`; no
migration was created, edited or executed (production or disposable —
disposable verification used `create_all`, as in prior phases).

## 17. Manual configuration required (production, by operators)

1. Configure developer prices per model (`POST /admin/pricing`) — their
   currency must match tenant wallet currency (INR today); mismatch now
   fails closed instead of mispricing.
2. Optionally configure provider cost rates on price versions for margin
   analytics (unknown otherwise, by design).
3. Fund wallets only via audited super-admin credits/adjustments until a
   verified payment integration exists.
4. Activate intended catalogue models/providers (Step 7) and routing rules
   (Step 8) per tenant.
5. Execute the reviewed Supabase default-privilege hardening SQL from the
   verification report only with separate explicit approval (unchanged).

## 18. Defects found and fixed in Step 10

1. **Disabled wallet → unhandled 500 in gateway** (`WalletInactive` not
   caught in either handler). → Clean recorded **403 `wallet_inactive`**
   rejection before provider invocation; admin adjustment on suspended
   wallet → **409** (was 500).
2. **Price/wallet currency mismatch silently mispriced** (any 3-letter
   price currency could debit an INR wallet unit-for-unit). → Fail-closed
   **503 `pricing_currency_mismatch`** before reservation/provider call.
3. **Admin actor not recorded** on credits/adjustments (routes discarded
   the admin context). → Actor email+id recorded in ledger descriptions.
4. **Wallet responses lacked id and lifetime totals** required by Phase 2.
   → `id`, `total_credited`, `total_debited` (ledger-derived).
5. **Missing endpoints**: own reservations, admin wallet list, admin
   tenant ledger view. → Added (paginated, authorized as above).

## 19. Known limitations

- Tenant-scoped wallets only (one per tenant) — per-user sub-wallets would
  need a schema/rework decision; current architecture is tenant-billing.
- Transaction currency is the wallet's; per-transaction currency column and
  dedicated actor column would each need a migration (not required for
  correctness in the single-currency deployment; documented trade-off).
- `REFUND` and `PAYMENT_CREDIT` flows are not wired (no payment
  integration); refunds would be admin adjustments until a payment
  provider exists.
- Reservation input estimate is heuristic (`chars/3`); adversarial
  tokenizations can make actual usage exceed the hold — handled safely by
  the over-reservation → reconciliation policy, never by negative balances.
- No per-request spend cap beyond token bounds + wallet balance
  (deliberately no arbitrary limits introduced).
- Production has no active prices or funded wallets (unchanged); enabling
  billing in production is an operator action (§17), not done here.

## Completion

Definition of Done (1)–(12) met with test evidence: **STEP 10 — COMPLETED**.
