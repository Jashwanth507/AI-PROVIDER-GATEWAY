# Evaluation Guide

A short, reproducible walkthrough of the AI Provider Gateway for reviewers.
Everything runs locally against a **disposable demo database** — no production
access, no paid provider calls.

## 1. Prerequisites

- Windows with PowerShell, Python 3.12, Node 20+.
- Top Billing credentials are **not** required for the demo (mock providers are used).
  `TB_API_KEY` in `backend/.env` enables the live provider (one smoke call is
  documented in `docs/live-topbilling-verification.md`).

## 2. Run it

```powershell
# backend
cd backend
.\.venv\Scripts\python -m alembic upgrade head      # against your dev database
.\.venv\Scripts\python scripts\seed_dev_data.py --yes
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# frontend (second terminal)
cd frontend
npm install
copy .env.example .env      # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev                # http://localhost:5173
```

API reference: http://127.0.0.1:8000/docs

## 3. Demo logins

| Role | Email | Password | Tenant |
|---|---|---|---|
| Super admin | `admin@example.com` | `DevPassword123!` | Demo Tenant |
| Developer | `dev@example.com` | `DevPassword123!` | Demo Tenant |
| Developer (2nd tenant) | `second@example.com` | `DevPassword123!` | Second Tenant |

Local development only. Change them for anything that leaves your machine.

## 4. How the playground key works

- The dashboard (**wallet, billing, balance**) authenticates with the JWT you get
  at login.
- The **Playground**, Models, Usage and request inspection call `/v1/*`
  generation endpoints, which require a gateway **API key** (`aig_live_…`).
- In the Playground click **"Create a temporary key"**:
  1. the UI calls `POST /api-keys` with your JWT,
  2. the backend returns a new key **once** (only its hash is stored),
  3. the frontend keeps it **in memory** for the session and uses it for `/v1/*`,
  4. it expires after 24 hours and can be revoked under **API Keys**.
- You can also paste an existing key. The seeded developer key lives in the
  gitignored `backend/.dev-seed.json` (never printed in chat or committed).

## 5. Ten-minute walkthrough

**Developer experience (`dev@example.com`)**

1. Login → **Dashboard**: wallet balance, month spend, charged requests, 7-day chart.
2. **API Keys** → create a key (shown once, copy it), then revoke it.
3. **Models**: catalogue with capabilities, streaming support and per-1M prices.
4. **Playground**:
   - Click "Create a temporary key".
   - Pick a mock model, run a request non-streaming, then toggle streaming.
   - Try all three APIs: Chat Completions, Responses, Anthropic Messages.
   - Press **Stop** during a stream (billing still finalizes server-side).
   - Check TTFT, token usage, cost and the request id.
5. **Billing**: wallet cards, ledger, payment history ("Payments not configured"
   without Razorpay keys), reservations.
6. **Usage** → look up the playground request id → **Request detail**
   (usage, charge, ledger entries).

**Admin experience (`admin@example.com`)**

1. **Admin → Overview**: KPIs, provider health, pricing readiness.
2. **Tenants / Users**: search, open a tenant drawer, suspend + reactivate.
3. **Providers**: disable/enable a provider (audited).
4. **Models & Pricing**: toggle a model, activate a new price version.
5. **Routing**: change strategy, reorder providers, watch the live preview.
6. **Wallets**: credit/adjust with a reason and explicit confirmation.
7. **Payments / Reconciliation / Analytics / Operations**: tables, charts,
   alert test button.
8. **Audit Logs**: every action above appears with before/after diffs.

**Isolation checks**

- Log in as `second@example.com`; its wallet and usage are separate.
- A developer visiting `/admin` sees "Super admin access required".
- A request id from another tenant returns 404 on request inspection.

## 6. Tests

```powershell
cd backend; .\.venv\Scripts\python -m pytest -q
cd frontend; npm test; npm run e2e   # e2e needs the seeded stack
```

Latest exact counts are in `docs/INTEGRATION_REPORT.md`.

## 7. Known limitations

- No embeddings or end-to-end tool calling.
- No admin MFA, invoices, or session spend caps.
- Razorpay checkout is unverified without merchant keys (webhook logic is
  mock-verified); hosted deployment, domain and production migration are pending.
- The mock provider is for demos only; production routing rejects mock adapters.

## Google sign-in (optional)

1. Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID
   (Web application).
2. Add `http://localhost:5173` (and your deployed origin) under **Authorized
   JavaScript origins**.
3. Set `GOOGLE_CLIENT_ID` in `backend/.env` and `VITE_GOOGLE_CLIENT_ID` in
   `frontend/.env`, then restart both servers.
4. New Google emails get a tenant + wallet; existing verified email accounts
   are linked. The button is hidden with a note when the client id is unset.
