# AI Provider Gateway — Backend

FastAPI backend for a multi-provider AI API gateway. It contains the Step 1
application foundation and the Step 2 database architecture: configuration,
logging, SQLAlchemy 2.0 models, Alembic migrations, tenant-isolation
foundations and health checks. Wallet business logic, routing logic, provider
adapters and authentication enforcement are intentionally not implemented yet.

## Requirements

- Python 3.12 (3.10+ works; 3.12 is what the environment was set up with)
- A Supabase project (only needed once you want database-backed features)

## Project structure

```
backend/
├── alembic/
│   ├── env.py               # imports Base metadata + DB_* settings
│   ├── script.py.mako
│   └── versions/            # initial schema migration
├── app/
│   ├── api/
│   │   ├── routes/
│   │   │   ├── api_keys.py  # /api-keys
│   │   │   ├── auth.py      # /auth
│   │   │   ├── chat.py      # /v1/chat/completions
│   │   │   └── health.py    # /health, /health/db
│   │   └── router.py       # aggregates route modules
│   ├── auth/               # passwords, JWT, scopes, dependencies, services
│   ├── integrations/       # Top Billing API client
│   ├── providers/          # adapter interface, registry, Top Billing/Gemini/mocks
│   ├── services/           # chat gateway orchestration + recording
│   ├── core/
│   │   ├── config.py       # settings from .env, URL.create()
│   │   └── logging.py
│   ├── db/
│   │   ├── base.py         # declarative base + naming convention
│   │   ├── health.py       # SELECT 1 connectivity check
│   │   ├── session.py      # engine, session factory, get_db, session_scope
│   │   └── tenant.py       # set_tenant_context for RLS
│   ├── models/             # tenants, users, api_keys, providers, models,
│   │                       # routing_rules, wallets, transactions,
│   │                       # usage_records, api_requests
│   ├── schemas/
│   ├── security/           # API key generation/hashing
│   ├── __init__.py
│   └── main.py             # app factory, CORS, lifespan
├── sql/
│   └── rls_policies.sql    # prepared Row Level Security policies
├── tests/
│   ├── conftest.py         # isolated SQLite database fixtures
│   ├── factories.py
│   ├── integration/        # opt-in PostgreSQL tests
│   ├── test_billing.py
│   ├── test_catalogue.py
│   ├── test_database.py
│   ├── test_health.py
│   ├── test_tenancy.py
│   └── test_usage.py
├── .env.example
├── .gitignore
├── alembic.ini
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## Setup

From `ai-provider-gateway/backend` (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

On macOS/Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

## Configuration

Settings are read from environment variables and `backend/.env`
(`.env.example` documents every option).

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` | `AI Provider Gateway` | Displayed in logs and OpenAPI |
| `APP_ENV` | `development` | Environment label |
| `DEBUG` | `false` | Debug flag |
| `LOG_LEVEL` | `INFO` | Root logging level |
| `API_V1_PREFIX` | `/v1` | Prefix for versioned API routes |
| `CORS_ORIGINS` | localhost:5173,3000 | Comma-separated allowed origins, or `*` |
| `DB_HOST` | _(empty)_ | Supabase pooler host |
| `DB_PORT` | `5432` | PostgreSQL port (session pooler) |
| `DB_NAME` | `postgres` | Database name |
| `DB_USER` | _(empty)_ | Pooler user, e.g. `postgres.<project-ref>` |
| `DB_PASSWORD` | _(empty)_ | Database password (secret, `.env` only) |
| `DB_SSLMODE` | `require` | SSL mode for the connection |
| `DB_POOL_SIZE` | `5` | SQLAlchemy pool size |
| `DB_MAX_OVERFLOW` | `10` | Pool overflow |
| `DB_POOL_TIMEOUT` | `30` | Seconds to wait for a connection |
| `DB_POOL_RECYCLE` | `1800` | Recycle connections after this many seconds |
| `DB_ECHO` | `false` | Echo SQL statements |
| `JWT_SECRET` | _(empty)_ | JWT signing secret (`.env` only; auth fails closed when empty) |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm (`HS256`/`HS384`/`HS512`) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token lifetime |
| `DEFAULT_PROVIDER` | `top_billing` | Explicit provider selection |
| `GEMINI_API_KEY` | _(empty)_ | Gemini server key (optional) |
| `OPENAI_API_KEY` | _(empty)_ | OpenAI server key (optional) |
| `ANTHROPIC_API_KEY` | _(empty)_ | Anthropic server key (optional) |

### Supabase PostgreSQL

1. Create a Supabase project.
2. Open **Project Settings → Database** and copy the **Session pooler**
   connection details (host, port `5432`, database, user).
3. Put them in `backend/.env` (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`).
4. Set `DB_PASSWORD` manually in `backend/.env`. Never commit it or put it in
   `.env.example`.
5. Keep `DB_SSLMODE=require`.

The connection URL is assembled with SQLAlchemy `URL.create()` using the
`psycopg` driver, so special characters in the password are escaped correctly.
The URL is never logged.

The app starts without a password (with a warning) so that health checks and
tests work offline; database-backed endpoints require it. The transaction
pooler (port `6543`) can reject prepared statements, so the session pooler is
preferred.

## Database architecture

The schema is defined with SQLAlchemy 2.0 declarative models in `app/models/`:

| Table | Purpose |
|---|---|
| `tenants` | Isolated customer accounts |
| `users` | Tenant members (`super_admin`, `tenant_admin`, `developer`) |
| `api_keys` | Hashed API keys (plaintext is never stored) |
| `providers` | Upstream providers (adapter type, priority, timeout) |
| `models` | Model catalogue with decimal per-token pricing |
| `routing_rules` | Per-tenant model/provider routing preferences |
| `wallets` | One prepaid wallet per tenant |
| `transactions` | Immutable financial ledger |
| `usage_records` | Measured token usage and cost per call |
| `api_requests` | Metadata-only request log (no prompts or keys) |

Key guarantees:

- UUID primary keys and UTC `timestamptz` timestamps.
- Money is `NUMERIC(18, 6)` (unit prices `NUMERIC(18, 8)`) — never float.
- `wallets` enforce `balance >= 0`, `reserved_balance >= 0` and
  `reserved_balance <= balance`, so available funds can never go negative.
- `transactions` is an append-only ledger with
  `UNIQUE (tenant_id, idempotency_key)`, so a retried request cannot be charged
  twice. Billing code must lock the wallet row (`SELECT ... FOR UPDATE`) in one
  transaction.
- Every tenant-owned table carries `tenant_id` with a `RESTRICT` foreign key, so
  a tenant cannot be deleted while financial history exists.
- Provider credentials are never stored in the database; adapters read them
  from environment variables or a secret manager.

Full details: [`docs/database-architecture.md`](../docs/database-architecture.md).

### Row Level Security

`sql/rls_policies.sql` contains prepared RLS policies for every tenant-owned
table, keyed on `app_current_tenant_id()`. They are intentionally **not**
applied by Alembic. The application sets the tenant per transaction with
`set_tenant_context(session, tenant_id)` (a no-op on SQLite). See the SQL file
and the architecture document for the usage and caveats.

## Database migrations

Alembic is configured in `alembic.ini` and `alembic/`. Online commands require
a configured `DB_PASSWORD`; offline SQL generation does not connect.

```powershell
python -m alembic upgrade head
python -m alembic revision --autogenerate -m "describe change"
python -m alembic downgrade -1
python -m alembic upgrade head --sql   # review SQL offline, no connection
```

## Authentication

Users register with email/password (Argon2id hashes) and receive a short-lived
JWT. API keys (`aig_live_<prefix>_<secret>`) are SHA-256 hashed, scoped and shown
only once; revocation is a soft delete. See
[`docs/authentication.md`](../docs/authentication.md) for endpoints, scopes,
curl examples and tenant-isolation rules.

Generate a local JWT secret and add it to `backend/.env`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## Unified API

`POST /v1/chat/completions` authenticates a developer API key (scope
`gateway:invoke`), calls the selected provider adapter and returns an
OpenAI-compatible response. See [`docs/unified-api.md`](../docs/unified-api.md).
Provider selection currently defaults to Top Billing; see
[`docs/provider-adapters.md`](../docs/provider-adapters.md). Streaming is not
yet forwarded (`stream=true` returns 501), and wallet settlement is not
implemented, so usage is recorded with NULL costs.

## Run

```powershell
cd ai-provider-gateway/backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --port 8000
```

- Health: <http://127.0.0.1:8000/health>
- Swagger UI: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- OpenAPI JSON: <http://127.0.0.1:8000/openapi.json>

## Tests

```powershell
cd ai-provider-gateway/backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

`pytest.ini` sets `testpaths = tests` and `pythonpath = .`, so no package
installation is required to run the suite.

Database tests run against an isolated in-memory SQLite database (foreign keys
enforced) and never touch Supabase. PostgreSQL integration tests are opt-in and
read-only:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://user:password@host:5432/test_db"
python -m pytest -m integration
```

Point `TEST_DATABASE_URL` at a disposable test database, never at production
data. Without it, integration tests are skipped.

## Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness probe (no database access) |
| GET | `/health/db` | Readiness probe: `SELECT 1` (503 when unconfigured/unreachable) |
| POST | `/auth/register` | Register a tenant and its first owner |
| POST | `/auth/login` | Exchange email/password for a JWT |
| GET | `/auth/me` | Current authenticated user (JWT) |
| POST | `/api-keys` | Create an API key (full key returned once) |
| GET | `/api-keys` | List API key metadata for the tenant |
| DELETE | `/api-keys/{key_id}` | Revoke an API key (soft delete) |
| POST | `/v1/chat/completions` | Unified chat completion (developer API key + `gateway:invoke`) |
| GET | `/v1/models` | Enabled model catalogue (developer API key + `models:read`) |
| GET | `/admin/models` | Full catalogue, including inactive (super-admin JWT) |
| POST | `/admin/models` | Add a catalogue model (super-admin JWT) |
| PATCH | `/admin/models/{model_id}` | Update catalogue metadata/availability (super-admin JWT) |
| GET | `/admin/providers` | List providers and sync state (super-admin JWT) |
| POST | `/admin/providers/sync` | Synchronize provider catalogues (super-admin JWT) |

## Scope notes

- No frontend yet. The unified `/v1/chat/completions` endpoint is implemented;
  streaming pass-through and wallet settlement are still pending.
- Provider adapters: Top Billing is live; Gemini, OpenAI and Anthropic adapters
  are implemented with mocked tests (OpenAI/Anthropic need credentials;
  Gemini streaming is not live-verified).
- Authentication and API key management are implemented (JWT + hashed,
  scoped API keys).
- Top Billing integration will be added through an adapter once the official
  credentials and API details are provided; nothing about that API is assumed
  or mocked here.
- `.env` is git-ignored; only `.env.example` is committed.
