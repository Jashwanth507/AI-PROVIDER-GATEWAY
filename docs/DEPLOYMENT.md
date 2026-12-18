# Deployment Guide

End-to-end hosting instructions: **Render** (backend), **Vercel** (frontend),
**Supabase** (PostgreSQL), **Upstash** (Redis), plus CORS, Google OAuth and a
post-deploy smoke test. Nothing here contains secrets.

Current production: website https://ai-provider-gateway-xpru.vercel.app,
API https://ai-provider-gateway-1.onrender.com (both auto-deploy `main`).

## 0. Prerequisites

- GitHub repo with this project (Render/Vercel deploy from it).
- Accounts: Render, Vercel, Supabase, Upstash, Google Cloud Console.
- Local tools: PostgreSQL client (optional), Node 20+, Python 3.12.

## 1. Supabase (database)

1. Dashboard → **New project** → name, region, strong database password.
2. **Connect** → copy the **Transaction pooler** string (port `6543`) or the
   **Session pooler** (port `5432`). Persistent FastAPI workers are documented
   to prefer direct/session mode; transaction mode also works because the app
   disables prepared statements.
3. Pooler compatibility: the app uses psycopg with
   `prepare_threshold=None` (`backend/app/db/session.py`; note `0` would prepare every query), which is the psycopg
   equivalent of disabling the asyncpg/statement cache. Keep it.
4. Build the URL with TLS:
   `postgresql+psycopg://postgres.<ref>:<password>@<pooler-host>:<port>/postgres?sslmode=require`
   and set it as `DATABASE_URL` on Render (or set the `DB_*` parts).
5. Migrations run at boot (`alembic upgrade head` in the start command).

## 2. Upstash (Redis)

1. Console → **Create database** → region near Render → TLS enabled.
2. Copy the `rediss://` URL (with password) → Render `REDIS_URL`.
3. Rate limits become shared across the 2 workers; without it the in-memory
   limiter is per process (documented fallback).

## 3. Render (backend)

1. **New** → **Blueprint** → select this repo (reads `render.yaml`), or
   **New Web Service** with:
   - Runtime **Docker**, root directory `backend`, Dockerfile `./Dockerfile`
   - Health check path `/health/ready`
   - Start command:
     `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 2`
2. Fill the environment variables (all are empty in `render.yaml` on purpose):

| Variable | Value |
|---|---|
| `APP_ENV` / `ENV` | `production` (already set) |
| `DATABASE_URL` | Supabase pooler URL with `sslmode=require` |
| `REDIS_URL` | Upstash `rediss://` URL |
| `TB_API_KEY` | your Top Billing key (secret) |
| `TB_BASE_URL` | `https://api.topbilling.in/v1` (already set) |
| `JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `PROVIDER_SECRET_KEY` | reserved for provider-key encryption (provider management phase) |
| `GOOGLE_CLIENT_ID` | `…apps.googleusercontent.com` |
| `CORS_ORIGINS` | `https://your-app.vercel.app,http://localhost:5173` |
| `SIGNUP_CREDIT` | e.g. `10` |
| `PRICING_MARKUP` | e.g. `1.3` |
| `REFRESH_COOKIE_SECURE` | `true` (already set) |
| `SECURITY_HSTS_ENABLED` | `true` (already set) |

3. Deploy. The app **fails fast** at startup if `JWT_SECRET`, the database,
   `TB_API_KEY` or a wildcard CORS origin is missing/invalid in production.
4. Note the service URL, e.g. `https://ai-provider-gateway.onrender.com`.

## 4. Vercel (frontend)

1. **Add New** → **Project** → import the repo → **Root Directory** `frontend`.
2. Framework preset **Vite**; build `npm run build`; output `dist`
   (`vercel.json` already adds the SPA rewrite).
3. Environment variable: `VITE_API_BASE_URL=https://ai-provider-gateway.onrender.com`
   (no trailing slash). Redeploy after changing it (Vite inlines env at build).
4. Optional: `VITE_GOOGLE_CLIENT_ID` for the Google button.

## 5. CORS

`CORS_ORIGINS` on Render must list the exact frontend origins (scheme + host +
port), comma separated, e.g. `https://your-app.vercel.app`. Wildcards are
rejected in production. Allowed headers already include `Authorization`,
`x-api-key`, `x-request-id`, `Idempotency-Key`; exposed headers include the
request id, `retry-after` and rate-limit headers.

## 6. Google OAuth origins

Google Cloud Console → **APIs & Services → Credentials** → your OAuth client:

- **Authorized JavaScript origins**: `https://your-app.vercel.app`,
  `http://localhost:5173` (and `http://127.0.0.1:5173` if used).
- Keep the same client id in Render `GOOGLE_CLIENT_ID` and Vercel
  `VITE_GOOGLE_CLIENT_ID`.

## 7. Production seed

From a machine with the production env (or Render shell):

```powershell
cd backend
$env:SUPER_ADMIN_EMAIL="ops@yourdomain.com"
$env:SUPER_ADMIN_PASSWORD="<strong password>"
python scripts/seed_production.py --yes
```

Creates only the platform super admin (+wallet) and syncs the Top Billing
catalogue. No demo data.

## 8. Smoke test

```powershell
.\scripts\smoke_prod.ps1 https://ai-provider-gateway.onrender.com
```

Checks health, readiness, Swagger, OpenAPI, public catalogue/pricing, gateway
auth and metrics protection. Exit code 0 = pass.

## 9. Rollback

- **Render**: Deploys → select the previous successful deploy → **Rollback**
  (code only; the database keeps its migrations). If a migration must be
  undone, run `alembic downgrade -1` deliberately against a verified backup.
- **Vercel**: Deployments → previous deployment → **Promote to Production**.
- **Database**: Restore from a Supabase backup into a new project only; never
  restore over production (see `docs/supabase-backup-restore-runbook.md`).
- **Redis outage**: the gateway degrades open except auth routes (fail closed);
  no action needed beyond monitoring.

## 10. Post-deploy checklist

- [ ] `/health/ready` is 200 and reports the database component ok.
- [ ] Landing page loads and lists models/prices.
- [ ] Register a user → onboarding → create key → playground works.
- [ ] Admin portal `/admin/login` works for the seeded super admin only.
- [ ] `smoke_prod.ps1` passes.
- [ ] No `.env` or secrets in the repository.
