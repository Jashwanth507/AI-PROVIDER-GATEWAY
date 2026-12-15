# Production Integration Verification

Date: 2026-12-15 · Repository: `Jashwanth507/AI-PROVIDER-GATEWAY` · Branch `main`
Git commit audited: `83a7c25` (this document adds one more commit).

## Deployment URLs

- Frontend (Vercel): https://ai-provider-gateway-lz12rk7pk-231501506-6906s-projects.vercel.app
- Backend (Render): https://ai-provider-gateway-1.onrender.com
- API docs: https://ai-provider-gateway-1.onrender.com/docs

## Environment variable status (names and status only, never values)

| Variable | Where | Status |
|---|---|---|
| `APP_ENV` | Render | CONFIGURED — `/health/ready` reports `environment: production` |
| `DATABASE_URL` (or `DB_*`) | Render | CONFIGURED — `/health/ready` database component `ok` |
| `JWT_SECRET` | Render | CONFIGURED (indirect) — production startup validation passes (`configuration: ok`) |
| `CORS_ORIGINS` | Render | PARTIAL — `http://localhost:5173` is allowed; the Vercel origin is **not** |
| `CORS_ORIGIN_REGEX` | Render | **NOT APPLIED** — Vercel-origin preflight returns 400 |
| `REFRESH_COOKIE_SECURE` | Render | UNVERIFIED (cannot be read from outside; required `true` for cross-site cookies) |
| `REDIS_URL` | Render | UNVERIFIED from outside |

Frontend: `VITE_API_BASE_URL` cannot be inspected from outside. The code at HEAD reads only
that variable and falls back to `https://ai-provider-gateway-1.onrender.com` in production
builds (never localhost).

## CORS verification (live, 2026-12-15)

| Check | Result |
|---|---|
| `OPTIONS /auth/login` from `https://ai-provider-gateway-lz12rk7pk-…vercel.app` | **FAIL** — 400 (origin not allowed by the deployed configuration) |
| `Access-Control-Allow-Origin` echoes the Vercel origin | FAIL (no header; request rejected) |
| Credentials allowed | Not reached (preflight rejected) |
| External origin `https://evil.example.com` rejected | **PASS** — 400 |
| Wildcard origin combined with credentials | PASS by code review: wildcard disables credentials (`allow_credentials=not allow_all_origins`) |

Root cause: the Render service has not been given `CORS_ORIGINS` containing the Vercel origin,
nor `CORS_ORIGIN_REGEX`. The application code already supports both (`backend/app/main.py:101`,
`backend/app/core/config.py:75`), covered by
`tests/test_reliability.py::test_cors_origin_regex_allows_vercel_previews`.

## Authentication verification

| Aspect | Status |
|---|---|
| Register / duplicate email / weak password | PASS (automated tests) |
| Login generic error + lockout after 5 failures | PASS (automated tests) |
| Access token (15 min JWT) | PASS (automated tests) |
| Refresh rotation, reuse rejection, logout revocation | PASS (automated tests) |
| Google sign-in (mocked verifier) | PASS (automated tests) |
| Live cross-origin login/cookie flow | BLOCKED — needs a deployed browser session with real credentials; creating production users is disallowed by the safety rules |

## Cookie verification

Code and test: with `REFRESH_COOKIE_SECURE=true` the refresh cookie is `HttpOnly`,
`Secure`, `SameSite=None`, `Path=/auth`, `Max-Age = REFRESH_TOKEN_EXPIRE_DAYS`.
Test: `tests/test_auth_security.py::test_refresh_cookie_is_cross_site_when_secure` (PASS).
Live cookie attributes: BLOCKED until the Render variable is set and the service redeployed.

## Test results (run at `83a7c25`)

| Suite | Result |
|---|---|
| Backend pytest | 421 passed, 16 skipped, 2 warnings |
| Frontend Vitest | 72 passed (11 files) |
| TypeScript | 0 errors |
| ESLint | 0 problems |
| `npm run build` | OK |

## Remaining blockers and manual steps

1. Render → Environment (then Manual Deploy):
   - `CORS_ORIGINS=https://ai-provider-gateway-lz12rk7pk-231501506-6906s-projects.vercel.app,http://localhost:5173`
   - `CORS_ORIGIN_REGEX=https://ai-provider-gateway-.*\.vercel\.app`
   - `REFRESH_COOKIE_SECURE=true`
   - (keep existing `APP_ENV=production`, `JWT_SECRET`, `DATABASE_URL`, `REDIS_URL`,
     `TB_API_KEY`; do not regenerate a working JWT secret)
2. Vercel → Settings → Environment Variables: `VITE_API_BASE_URL=https://ai-provider-gateway-1.onrender.com`
   for Production and Preview, then redeploy. Deployment Protection must be off for public testing.
3. After both redeploy, re-run the CORS preflight and the browser flow.

## Screenshots

None available for production yet (browser flow blocked on the steps above).
