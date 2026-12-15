# Frontend ↔ Backend Integration Report

Date: 2026-12-15 · Evidence-only: every page below was loaded in a real browser
(Playwright, Chromium 160) against a running backend on `http://127.0.0.1:8000`
backed by a **disposable PostgreSQL 16.2** database (migrations at head
`a4d9e2c7b1f8`), with the Vite frontend on `http://localhost:5173`.

Seeded demo logins (development only): `admin@example.com` (super admin, demo
tenant), `dev@example.com` (demo tenant), `second@example.com` (second tenant)
— password `DevPassword123!`. API keys live in the gitignored
`backend/.dev-seed.json` and are never printed.

Screenshots: `docs/screenshots/01…12` (captured by the specs).

## Page matrix

| Area | Page | Status | Evidence |
|---|---|---|---|
| User | Login | **PASS** | login/redirect/validation/theme/404 specs |
| User | Dashboard | **PASS** | wallet, spend, requests, 7-day chart from ledger; `01-user-dashboard.png` |
| User | API Keys | **PASS** | create (shown once) → clipboard copy → revoke; `02-api-keys.png` |
| User | Models | **PASS** | catalogue + capability filter; `03-models.png` |
| User | Playground | **PASS** | Chat/Responses/Messages × non-stream + stream, Stop, TTFT, cost, request id; `04-playground.png` |
| User | Wallet & ledger | **PASS** | balances, paginated ledger, reservations |
| User | Top-up | **FIXED** | hooks sent the API key to JWT-only top-up endpoints (401). Now JWT; missing Razorpay keys show an explicit "Payments not configured" state |
| User | Usage | **PASS** | ledger date filters + request lookup |
| User | Request detail | **FIXED** | money fields are decimal strings, not objects; page rendered empty before |
| User | Webhooks | **PASS** | endpoint list/create (secret shown once)/disable |
| User | Settings | **PASS** | profile name, change password, theme (new APIs) |
| User | Docs | **PASS** | quickstart, auth, endpoints, streaming, error codes |
| Admin | Overview | **PASS** | KPIs, circuits, reconciliation count, pricing readiness; `07-admin-overview.png` |
| Admin | Tenants | **PASS** | list, detail drawer, suspend/activate with confirm; `08-admin-tenants.png` |
| Admin | Users | **PASS** | search + pagination |
| Admin | Providers | **FIXED** | no enable/disable API existed → added `PATCH /admin/providers/{id}` (audited) |
| Admin | Models & pricing | **PASS** | enable/disable, edit, create, new price version |
| Admin | Routing | **PASS** | strategy, provider order, live preview fed by the real engine config; `09-admin-routing.png` |
| Admin | Wallets | **PASS** | credit / adjustment with reason + explicit confirmation |
| Admin | Transactions & payments | **PASS** | wallet ledger per tenant, payment orders table |
| Admin | Reconciliation | **PASS** | queue + detail + settle/release/keep-pending (empty-state verified) |
| Admin | Analytics | **PASS** | KPIs, token chart, models/providers tables, errors; `10-admin-analytics.png` |
| Admin | Operations & alerts | **PASS** | circuits, stale reservations, test alert (honest `delivered=false` without a destination); `11-admin-operations.png` |
| Admin | Audit Logs | **PASS** | filters + before/after diff; `12-admin-audit.png` |
| Admin | Webhooks | **FIXED** | no admin listing API existed → added `GET /admin/webhooks` + `GET /admin/webhook-deliveries` |

No page is **BLOCKED** in this environment.

## Cross-checks (all executed)

| Check | Result |
|---|---|
| Playground request lowers the wallet by exactly the recorded charge | **PASS** — BigInt micro-unit comparison of wallet delta vs `usage.total_cost` |
| Admin sees the same request | **PASS** — `/admin/analytics/overview.total_requests` > 0 after the user request |
| Disabling a provider falls back to the next | **PASS** — 200 with one provider disabled, 503 with none, restored afterwards |
| Tenant A cannot see tenant B's request | **PASS** — A: `404`, B (owner): `200` |
| Normal user on `/admin` | **PASS** — UI shows "Super admin access required"; API `403` |
| Empty wallet | **PASS** — `402`, UI shows "Insufficient balance" + "Top up wallet" link |
| Invalid/expired JWT | **PASS** — session cleared, redirected to `/login` |

## Fixes applied during integration

1. **CORS** (`backend/app/main.py`): `x-request-id` was not an allowed header and `PUT` was not an allowed method, so preflights failed (400) and every browser call broke; custom response headers (`x-request-id`, `retry-after`, rate-limit) were not exposed to JS.
2. **Role casing** (`frontend`): the backend returns `super_admin`/`developer`; the UI compared `SUPER_ADMIN`/`DEVELOPER`, so admin routes were wrongly forbidden.
3. **Mock adapter**: not registered in the runtime registry, missing `provider_name`, and no streaming support (now registered outside production with a deterministic chunked stream).
4. **Top-up auth**: `/v1/wallet/topups` is JWT-authenticated; the hooks were sending the API key.
5. **Money shapes**: request inspection returns decimal strings for `developer_charge`, `usage.total_cost` and ledger `amount`; the pages treated them as `{amount, currency}` objects.
6. **Missing admin APIs**: `PATCH /admin/providers/{id}`, `GET /admin/webhooks`, `GET /admin/webhook-deliveries` added with audit entries.
7. **Seed script**: second tenant + user, routing rules for both tenants, prices for both mock providers, same model name on two providers (so routing order is meaningful).

## Test counts (exact, this run)

| Suite | Result |
|---|---|
| Backend pytest | **396 passed, 16 skipped, 0 failed** (skips are opt-in: live/Supabase/disposable-PG) |
| Frontend Vitest | **62 passed** |
| Playwright E2E | **12 passed** (5 integration flows + 4 login specs + 3 seeded admin flows) |
| TypeScript | 0 errors |
| ESLint | 0 problems |
| Production build | OK |

Integration specs run against the seeded stack with
`RATE_LIMIT_AUTH_PER_MINUTE=1000` (many logins in one minute) and
`CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173`.

## One explicit live Top Billing smoke call

Through the gateway, `max_completion_tokens: 8`, model `tb-deepseek-v4-flash`:
gateway request `gw_99a0837d3aeb491c943295a14c7f6a38`, upstream
`tb_req_xtVF6qbDABao4fQfTaGFkCn0`, 11 input + 1 output tokens, developer charge
₹0.000070, provider cost ₹0.000014, wallet ledger `reservation → settlement →
release` (settled). No other paid calls were made.

## Remaining limitations

- Razorpay checkout cannot complete without merchant keys (the UI shows the
  not-configured state; the webhook path is covered by mocked-sandbox tests).
- The live TB smoke used the real key once; broader TB model coverage is not
  re-verified here.
- Recharts/Playwright console warnings from React Router v6 future flags are
  informational only.
