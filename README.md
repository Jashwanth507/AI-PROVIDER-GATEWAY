# AI Provider Gateway

A production-oriented, multi-provider AI API gateway: one unified API in front of
several AI providers, with a model catalogue, intelligent routing, usage
metering, a prepaid wallet, API-key auth with multi-tenancy, and React
dashboards for developers and super admins.

![Architecture](docs/assets/architecture.svg)

## Features

- **Unified API**: OpenAI-compatible Chat Completions, OpenAI Responses and
  Anthropic Messages, all with SSE streaming.
- **Provider adapters**: Top Billing (live), Gemini, OpenAI, Anthropic, mock.
- **Model catalogue & routing**: priority / cheapest / explicit pin, circuit
  breaker, safe fallback (never retries ambiguous paid calls).
- **Metering & billing**: provider-reported tokens, versioned Decimal pricing,
  developer charge vs provider cost.
- **Prepaid wallet**: row-locked reserve → settle → release, immutable ledger,
  idempotent operations, spend caps, reconciliation queue.
- **Auth & tenancy**: JWT users (roles) for the dashboard, hashed API keys with
  scopes/expiry/IP allowlist for the gateway, tenant isolation in every query,
  and optional Google sign-in (ID-token flow, enabled by `GOOGLE_CLIENT_ID`).
- **Payments**: Razorpay top-ups with signature-verified, exactly-once webhook
  crediting.
- **Observability**: health probes, Prometheus metrics, structured logs with
  secret redaction, alerting, signed tenant webhooks.
- **Frontend**: React 18 + TypeScript dashboards (user + super-admin),
  streaming playground, billing screens, dark/light mode, responsive layout.

## Repository layout

```
backend/   FastAPI app, providers, routing, wallet, payments, migrations, tests
frontend/  React + TypeScript dashboards (Vite)
docs/      Architecture, API contract, audits and runbooks
scripts/   Staging/backup/verification PowerShell + Python tooling
ops/       Prometheus configuration
```

## Quick start

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env    # fill DB_* / JWT_SECRET / TB_API_KEY locally (never commit)
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

### Seed demo data

Creates a demo tenant, an admin, a developer user, a funded wallet, mock
providers and sample usage (no paid calls):

```powershell
cd backend
$env:APP_ENV="development"
.\.venv\Scripts\python scripts\seed_dev_data.py --yes
```

Demo logins (local development only): see the table below.

## Demo logins & the playground key

After running the seed script:

| Role | Email | Password | Tenant |
|---|---|---|---|
| Super admin | `admin@example.com` | `DevPassword123!` | Demo Tenant |
| Developer | `dev@example.com` | `DevPassword123!` | Demo Tenant |
| Developer (2nd tenant) | `second@example.com` | `DevPassword123!` | Second Tenant |

These are local development credentials only. The seeded gateway API keys are
written to the gitignored `backend/.dev-seed.json` (never printed or committed).

**How the playground key works**

- Wallet, billing and dashboard reads use your logged-in **JWT**.
- The **Playground**, Models, Usage and request inspection call `/v1/*`
  generation endpoints, which require a gateway **API key**.
- In the Playground, click **"Create a temporary key"**: the UI calls
  `POST /api-keys` with your JWT and creates a 24-hour key named
  `playground-<timestamp>` with `models:read` + `gateway:invoke`, then connects
  it to the session. It is kept in memory only (never localStorage) and is
  cleared on reload.
- You can also paste an existing `aig_live_…` key. Keys are stored hashed
  server-side and can never be displayed again.
- Revoke temporary keys anytime under **API Keys**.
- **Sign in with Google** (optional): set `GOOGLE_CLIENT_ID` in `backend/.env` and
  `VITE_GOOGLE_CLIENT_ID` in `frontend/.env`, and add `http://localhost:5173`
  (plus your deployed origin) to the client's **Authorized JavaScript origins**
  in the Google Cloud console. Unknown emails must register first; the backend
  verifies the Google ID token before issuing a gateway JWT.
- A full evaluator walkthrough is in `EVALUATION_GUIDE.md`.

### Frontend

```powershell
cd frontend
npm install
copy .env.example .env    # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev              # http://localhost:5173
```

## Tests

```powershell
# backend (392-suite; opt-in PostgreSQL concurrency needs WALLET_TEST_DATABASE_URL)
cd backend
.\.venv\Scripts\python -m pytest -q

# frontend unit tests
cd frontend
npm test

# frontend E2E (login/theme/404 specs run without a backend; needs browsers once)
npx playwright install chromium
npm run e2e
```

The authenticated E2E specs (`e2e/integration/`) run against the seeded stack:
backend on `:8000` with a disposable database (`alembic upgrade head` +
`python scripts/seed_dev_data.py --yes`), frontend on `:5173` started with
`VITE_API_BASE_URL=http://127.0.0.1:8000`, and the backend started with
`CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173` and
`RATE_LIMIT_AUTH_PER_MINUTE=1000` (many logins per minute). Results are
summarized in `docs/INTEGRATION_REPORT.md`.

## Live deployment

| Service | URL |
|---|---|
| Frontend | _pending (Vercel)_ |
| API | _pending (Render)_ |
| API docs (Swagger) | _pending (`<API_URL>/docs`)_ |

Deployment guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) ·
Evaluator walkthrough: [EVALUATION_GUIDE.md](EVALUATION_GUIDE.md)

## Documentation

- `docs/SPEC.md` — buildathon problem statement and requirement status
- `docs/ARCHITECTURE.md` — pipeline, components, DB tables, routing/billing rules
- `docs/frontend-api-contract.md` — complete API contract for the dashboards
- `docs/unified-api.md`, `docs/streaming.md` — API surface and SSE formats
- `docs/wallet-billing.md`, `docs/step-10-prepaid-wallet-billing.md` — billing design
- `docs/live-topbilling-verification.md` — live Top Billing proof (chat + streaming)
- `docs/complete-project-re-audit-report.md` — latest audit with fixes applied
- `docs/deployment-readiness.md` — production readiness blockers

## Limitations

- No embeddings or end-to-end tool calling (adapters expose chat/streaming).
- No response-replay idempotency (wallet-level idempotency is implemented).
- No admin MFA, user/tenant management APIs, routing-rules admin API, audit-log
  API or invoices yet (screens show an honest "Coming soon").
- Tenant-level usage analytics API is missing (admin analytics only).
- Razorpay live sandbox is unverified without merchant test credentials; PITR
  and paid Supabase backups are not enabled.
- The frontend stores the dashboard JWT in memory (sessionStorage reload
  fallback) and the gateway API key in memory only.

## Future work

- Live Razorpay test-mode verification and invoicing/GST policy.
- Admin MFA and dual approval for financial actions.
- Tenant analytics endpoint, session spend caps, TPM/concurrency limits.
- Supabase staging project, pooler verification and restore rehearsal.
- Hosting, domain, HTTPS and production migration/pricing activation.
