# Evaluation Guide

A short, reproducible walkthrough for reviewers. Everything runs locally
against a disposable database. No production access and no shared passwords:
you create every account yourself.

## 1. Prerequisites

- Windows with PowerShell, Python 3.12, Node 20+.
- A PostgreSQL database (local or a Supabase staging project) and, optionally,
  Top Billing credentials in `backend/.env`.

## 2. Run it

Follow the README "Getting started" steps:

1. `backend/.env` configured (DB_*, JWT_SECRET, TB_API_KEY, optionally
   SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD, GOOGLE_CLIENT_ID).
2. `python -m alembic upgrade head`
3. `python -m scripts.create_superadmin` (idempotent; never prints the password)
4. Start the backend: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
5. Start the frontend: `npm run dev` in `frontend/` → http://localhost:5173
6. Sign in at `/admin/login`, open **Providers → Sync catalogue** to import the
   Top Billing models.

## 3. Accounts you create

| Purpose | How | Notes |
|---|---|---|
| Super admin | `python -m scripts.create_superadmin` | Only source of admins. No UI path. |
| Operator promotion | `python -m scripts.promote_admin <email>` | CLI only, audit-logged. |
| Normal user | Sign up at `/register` | Gets a tenant + wallet with `SIGNUP_CREDIT`. |

## 4. Ten-minute walkthrough

**User experience**

1. `/register` → create a user → onboarding (top up, create key, playground).
2. **API Keys** → create a key (shown once), copy it, revoke it.
3. **Models** → catalogue with capabilities, prices and provider labels.
4. **Playground** → connect a key, run Chat / Responses / Messages, stream,
   press Stop, check TTFT, cost and request id.
5. **Billing / Usage** → wallet, ledger, reservations, request detail.

**Admin experience**

1. `/admin/login` with the super admin → **Overview** (KPIs, provider balance).
2. **Tenants / Users** → search, detail drawer, suspend + reactivate.
3. **Providers** → enable/disable, sync catalogue.
4. **Models & Pricing** → toggle a model, activate a price version.
5. **Routing** → strategy, provider order, live preview.
6. **Wallets** → credit/adjust with reason + confirmation.
7. **Operations / Audit Logs** → alert test button, before/after diffs.

**Isolation checks**

- A developer opening `/admin` lands on the admin portal login and cannot enter.
- A request id from another tenant returns 404 on inspection.

## 5. Tests

```powershell
cd backend; .\.venv\Scripts\python -m pytest -q
cd frontend; npm test; npm run e2e
```

Latest exact counts are kept in the repository docs.

## 6. Known limitations

- No embeddings or end-to-end tool calling.
- No admin MFA, invoices, or session spend caps.
- Razorpay checkout needs merchant keys (webhook logic is mock-verified).
- Hosted on free tiers (Vercel + Render + Supabase); the API sleeps when idle (~50 s cold start) and there is no custom domain yet.

Live site: https://ai-provider-gateway-xpru.vercel.app · API: https://ai-provider-gateway-1.onrender.com/v1 · Swagger: https://ai-provider-gateway-1.onrender.com/docs
