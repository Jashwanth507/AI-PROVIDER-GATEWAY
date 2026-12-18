# AI Provider Gateway

A production-oriented, multi-provider AI API gateway: one unified API in front of
several AI providers, with a model catalogue, intelligent routing, usage
metering, a prepaid wallet, API-key auth with multi-tenancy, and React
dashboards for developers and super admins.

![Architecture](docs/assets/architecture.svg)

## Features

- **Unified API**: OpenAI-compatible Chat Completions, OpenAI Responses and
  Anthropic Messages, all with SSE streaming.
- **Provider adapters**: Top Billing (primary), Gemini, OpenAI, Anthropic, mock
  (development only, never routed in production).
- **Model catalogue & routing**: priority / cheapest / explicit pin, circuit
  breaker, safe fallback (never retries ambiguous paid calls).
- **Metering & billing**: provider-reported tokens, versioned Decimal pricing,
  developer charge vs provider cost, reconciliation queue.
- **Prepaid wallet**: row-locked reserve → settle → release, overrun charging,
  immutable ledger, idempotent operations, spend caps.
- **Auth & tenancy**: JWT users for the dashboard, hashed API keys for the
  gateway, tenant isolation everywhere, optional Google sign-in.
- **Observability**: health probes, Prometheus metrics, structured logs with
  secret redaction, alerting, signed tenant webhooks.
- **Frontend**: React 18 + TypeScript (Vite) user dashboard, hidden admin portal
  at `/admin`, streaming playground, billing screens, dark/light mode.

## Architecture

![AI Provider Gateway architecture](docs/architecture/architecture.png)

### Database ER diagram

![ER diagram](docs/architecture/er-diagram-handdrawn.png)

More diagram files are in [`docs/architecture/`](docs/architecture/): the
hand-drawn ER diagram as a PDF, the classic Chen-notation ER diagram (PNG and
PDF), and the slide-format ER diagram in light and dark versions.

## Repository layout

```
backend/   FastAPI app, providers, routing, wallet, payments, migrations, tests
frontend/  React + TypeScript dashboards (Vite)
docs/      Architecture, API contract, deployment and audit documents
scripts/   Operational PowerShell scripts (smoke test, backups, staging checks)
ops/       Prometheus configuration
```

## Getting started

### 1. Backend environment

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env
# Fill DB_* (Supabase pooler), JWT_SECRET (>= 32 chars), TB_API_KEY,
# GOOGLE_CLIENT_ID (optional), SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD.
# Never commit .env.
```

### 2. Migrate the database

```powershell
.\.venv\Scripts\python -m alembic upgrade head
```

### 3. Create the super admin (official bootstrap)

```powershell
# reads SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD from the environment or .env
.\.venv\Scripts\python -m scripts.create_superadmin
```

Idempotent; the password is never printed. To give an existing account admin
access, operators use the audit-logged CLI:

```powershell
.\.venv\Scripts\python -m scripts.promote_admin user@example.com
```

There is **no API or UI path** to become an admin, and self-registered users can
never be admins.

### 4. Sync the Top Billing catalogue

Start the backend, sign in at `http://localhost:5173/admin/login`, then
**Providers → Sync catalogue** (or `POST /admin/providers/sync`). Models become
available in the catalogue, the Playground picker and the landing page.

### 5. Frontend

```powershell
cd frontend
npm install
copy .env.example .env     # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev               # http://localhost:5173
```

### 6. First real accounts

- **User**: open `http://localhost:5173/register` and sign up. A tenant and a
  prepaid wallet (with `SIGNUP_CREDIT`) are created; then create an API key and
  call the gateway.
- **Admin**: open `http://localhost:5173/admin/login` with the super admin you
  created in step 3.

There are no shared demo accounts or passwords.

## Tests

```powershell
# backend (PostgreSQL concurrency tests are opt-in via WALLET_TEST_DATABASE_URL)
cd backend
.\.venv\Scripts\python -m pytest -q

# frontend unit tests
cd frontend
npm test

# browser E2E (needs a running backend + frontend stack; browsers once)
npx playwright install chromium
npm run e2e
```

Deployment guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) ·
Evaluator walkthrough: [EVALUATION_GUIDE.md](EVALUATION_GUIDE.md)

## Live demo

| Service | URL | Status |
|---|---|---|
| Frontend | _pending (Vercel)_ | not deployed yet |
| API | https://ai-provider-gateway-1.onrender.com | live |
| API docs (Swagger) | https://ai-provider-gateway-1.onrender.com/docs | live |

The Render API runs on the free tier: the first request after idling can take
~50 seconds (cold start) while the instance spins up; subsequent requests are fast.

### Production verification (2026-12-15)

| Step | Result | Request id | Charge |
|---|---|---|---|
| Backend warm-up `GET /health/ready` | **PASS** (200, production, database ok, first attempt) | — | — |
| Frontend `/login`, `/playground` load | BLOCKED — frontend not deployed (no Vercel URL/token) | — | — |
| Register → dashboard signup credit | BLOCKED — needs the deployed frontend | — | — |
| Playground streaming + exact charge → Usage | BLOCKED — needs the deployed frontend | — | — |
| Invalid key 401 / unaffordable 402 | BLOCKED — needs the deployed frontend | — | — |
| Admin portal screens + new e2e user | BLOCKED — no `SUPER_ADMIN_EMAIL/PASSWORD` in the local secrets file | — | — |
| Direct refresh on `/playground`, `/admin` | BLOCKED — needs the deployed frontend | — | — |

The production spec is ready at `frontend/e2e/prod.spec.ts` (excluded from the
normal run) and runs with `PROD_URL`, `SUPER_ADMIN_EMAIL` and
`SUPER_ADMIN_PASSWORD` in the environment.

## Documentation

- `docs/SPEC.md` — buildathon problem statement and requirement status
- `docs/ARCHITECTURE.md` — pipeline, components, DB tables, routing/billing rules
- `docs/frontend-api-contract.md` — complete API contract for the dashboards
- `docs/unified-api.md`, `docs/streaming.md` — API surface and SSE formats
- `docs/wallet-billing.md`, `docs/step-10-prepaid-wallet-billing.md` — billing design
- `docs/live-topbilling-verification.md` — live Top Billing proof
- `docs/complete-project-re-audit-report.md` — latest audit with fixes applied
- `docs/deployment-readiness.md` — production readiness blockers
- `docs/DEPLOYMENT.md` — hosting runbook

## Limitations

- No embeddings or end-to-end tool calling (adapters expose chat/streaming).
- No response-replay idempotency (wallet-level idempotency is implemented).
- No admin MFA, invoices, or session spend caps.
- Razorpay checkout requires merchant keys; the webhook path is mock-verified.
- Hosting, domain and the production migration are pending (see deployment docs).

## Future work

- Live Razorpay verification and invoicing/GST policy.
- Admin MFA and dual approval for financial actions.
- Provider-management wizard (connect → models → review) with encrypted keys.
- Hosting, domain, HTTPS and production pricing activation.
