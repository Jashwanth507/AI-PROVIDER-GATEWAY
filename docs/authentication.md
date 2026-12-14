# Authentication and API Keys

Backend authentication for the Multi-Provider AI API Gateway.

## 1. Model

- **Users** authenticate with email + password and receive a short-lived JWT.
- **API keys** are created by authenticated users and are used by clients of the
  gateway (`Authorization: Bearer aig_live_...`).
- Every user belongs to exactly one **tenant**. Tenants and users are created
  together at registration; the first user is the tenant owner
  (`tenant_admin`).

Passwords are hashed with **Argon2id**. API keys are random 256-bit secrets
stored only as SHA-256 hashes. Neither passwords nor API keys are ever logged.

## 2. Environment variables

Add to `backend/.env` (never commit it):

```dotenv
JWT_SECRET=<64+ random characters>
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
```

Generate a local secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Do not reuse the database password, and do not commit the secret. When
`JWT_SECRET` is empty, `/auth/login` and protected endpoints fail closed with
`503`.

## 3. Registration

`POST /auth/register`

```bash
curl -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Ada Lovelace",
    "email": "ada@example.com",
    "password": "StrongPass123",
    "tenant_name": "Analytical Engines"
  }'
```

- Email is validated and normalized to lowercase.
- Password: 10–128 characters, at least one letter and one digit.
- The tenant slug is derived from `tenant_name`; collisions get a random suffix.
- Emails are globally unique (login is email-based).
- The client cannot choose its role or tenant id.
- Tenant and owner user are created in one transaction.

Response `201`:

```json
{
  "id": "<uuid>",
  "email": "ada@example.com",
  "full_name": "Ada Lovelace",
  "role": "tenant_admin",
  "status": "active",
  "created_at": "2026-12-14T12:00:00Z",
  "tenant": {"id": "<uuid>", "name": "Analytical Engines", "slug": "analytical-engines"}
}
```

Errors: `409` duplicate email / slug conflict, `422` validation.

## 4. Login and JWT

`POST /auth/login`

```bash
curl -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "ada@example.com", "password": "StrongPass123"}'
```

Response:

```json
{"access_token": "<jwt>", "token_type": "bearer", "expires_in": 1800}
```

Invalid credentials, inactive users and inactive tenants all return the same
`401 {"detail": "Invalid email or password"}`.

`GET /auth/me` returns the current user:

```bash
curl http://localhost:8000/auth/me -H "Authorization: Bearer <jwt>"
```

The JWT is signed with `HS256` (configurable), validated for signature and
expiry, and its `tenant_id` claim is **not trusted**: the tenant is re-read from
the user's database record on every request.

## 5. API key management

All endpoints require a JWT.

### Create

`POST /api-keys`

```bash
curl -X POST http://localhost:8000/api-keys \
  -H "Authorization: Bearer <jwt>" \
  -H "Content-Type: application/json" \
  -d '{"name": "CI key", "scopes": ["models:read", "gateway:invoke"]}'
```

```json
{
  "id": "<uuid>",
  "name": "CI key",
  "key_prefix": "<12-char prefix>",
  "scopes": ["models:read", "gateway:invoke"],
  "created_at": "...",
  "expires_at": null,
  "revoked_at": null,
  "last_used_at": null,
  "is_active": true,
  "user_id": "<uuid>",
  "api_key": "aig_live_<prefix>_<secret>"
}
```

`api_key` is returned **only in this response**. It is stored as a SHA-256 hash
and cannot be retrieved again.

Defaults: `scopes` is `["models:read"]` (least privilege), `expires_at` is
optional and must be in the future.

### List

`GET /api-keys`

```bash
curl http://localhost:8000/api-keys -H "Authorization: Bearer <jwt>"
```

Returns metadata only: no full key and no hash. Developers see their own keys;
tenant admins see all keys in their tenant. Revoked keys remain listed with
`revoked_at` set.

### Revoke

`DELETE /api-keys/{key_id}`

```bash
curl -X DELETE http://localhost:8000/api-keys/<key_id> \
  -H "Authorization: Bearer <jwt>"
```

Revocation is a soft delete: `revoked_at` is set and `is_active` becomes false.
The row is never deleted. Revoking an already-revoked key is idempotent.
Cross-tenant ids return `404`; developers cannot revoke another user's key
(`403`).

## 6. Using an API key

Once gateway endpoints exist (Step 4+), clients call them with the key:

```bash
curl http://localhost:8000/v1/models \
  -H "Authorization: Bearer aig_live_<prefix>_<secret>"
```

The authentication dependency (`get_api_key_context`) is implemented and
tested; no public gateway route uses it yet.

The authentication dependency:

1. Parses the fixed-length public prefix from the key.
2. Loads all keys with that prefix (prefixes are not unique).
3. Verifies the secret hash with a constant-time comparison.
4. Rejects inactive, expired or revoked keys.
5. Loads the owning user and tenant and rejects inactive ones.
6. Verifies the key's user actually belongs to the key's tenant.
7. Updates `last_used_at` best-effort.
8. Returns `{tenant_id, user_id, api_key_id, scopes}` from database records.

## 7. Scopes

| Scope | Meaning |
|---|---|
| `models:read` | Read the model catalogue |
| `gateway:invoke` | Invoke models through the gateway |

Unknown scopes are rejected with `422` at creation. `require_scope("...")`
returns a FastAPI dependency that raises `403` when the key lacks the scope.

## 8. Tenant isolation

The backend connects as `postgres`, which has `BYPASSRLS`, so RLS is **not** a
control on backend queries. Isolation is enforced in code:

- The tenant always comes from an authenticated database record (user row or
  API key row), never from a request body, query parameter or JWT claim alone.
- All tenant-owned queries use `tenant_scoped(...)` from
  `app/auth/scoping.py` with the context tenant id.
- API key listings/revocations filter by tenant at the SQL level.
- The prepared RLS policies in `sql/rls_policies.sql` remain defense in depth
  for non-bypass roles.

## 9. Testing

```powershell
cd ai-provider-gateway/backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

Unit/API tests use an isolated in-memory SQLite database and a test-only JWT
secret. They never touch Supabase. PostgreSQL integration tests remain opt-in
via `TEST_DATABASE_URL`.
