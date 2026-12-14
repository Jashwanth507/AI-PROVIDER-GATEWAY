# Step 7 — Model Catalogue and Management

**STEP 7 — COMPLETED FOR CONFIGURED PROVIDERS** (Top Billing, Gemini) ·
Date: 2026-12-14 · Alembic head (unchanged, no migration): `d1777fae1e0b` ·
Production database modified: **none** (live sync verification ran only
against a disposable PostgreSQL; see Synchronization).

Statuses: `VERIFIED` · `IMPLEMENTED BUT UNVERIFIED` · `FAILED` ·
`NOT CONFIGURED` · `NOT APPLICABLE`

## Architecture

The catalogue already existed and was audited as-is; no rebuild was needed.
Components:

- **Database**: `providers` + `models` tables (`app/models/provider.py`,
  `app/models/model.py`), created by earlier migrations (initial schema +
  catalogue metadata extension). Developer billing prices live separately in
  versioned `model_prices` (Step billing) and are never touched by catalogue
  sync.
- **Service**: `app/services/catalogue.py` — public/admin listing, admin
  create/update, and synchronization (`sync_top_billing_catalogue`,
  `sync_gemini_catalogue`, `sync_mock_catalogue`, `sync_all_catalogues`).
- **Registry integration**: `ProviderRegistry` (`app/providers/registry.py`)
  built per request in `app/providers/dependencies.py` with the four
  adapters. Catalogue sync uses the same configured clients
  (`TopBillingClient`, `GeminiProvider`).
- **Routing resolution**: `RoutingEngine.resolve_candidates` joins
  `models.provider_id -> providers.id`, matches the requested id against
  `model_name` **or** `public_model_id`, filters to active models on active
  providers, then requires the provider type to be registered **and**
  configured (mock providers excluded in production) before capability
  checks. Step 8 intelligent routing was not redesigned.

## Database structure

`models` (UUID PK, `TimestampMixin`: `created_at` + `updated_at`):

| Field | Type / constraint | Notes |
|---|---|---|
| `id` | UUID PK | Catalogue entry id |
| `provider_id` | FK `providers.id` `RESTRICT`, NOT NULL | Required association; a model cannot exist provider-less |
| `model_name` | string(128), NOT NULL | Provider-side identifier; `UNIQUE(provider_id, model_name)` prevents duplicates per provider |
| `public_model_id` | string(128), indexed, nullable | Public alias matched by routing alongside `model_name` |
| `display_name` | string(128), NOT NULL | Defaults to `model_name` when a listing omits it |
| `capabilities` | JSON list, nullable | e.g. Top Billing `["chat","streaming"]`, Gemini generation methods |
| `input_modalities` / `output_modalities` | JSON list, nullable | Unknown stays NULL (never invented) |
| `context_window`, `max_output_tokens` | int, nullable, `> 0` checks | Only set when the provider reports them |
| `provider_metadata` | JSON, nullable | Provider-specific extras (e.g. `owned_by`, Gemini `description`) |
| `input_price` / `output_price` | `NUMERIC(18,8)`, nullable, `>= 0` checks | Legacy catalogue columns; NULL = unknown, not free. Sync never writes them. Billing uses `model_prices`. |
| `supports_streaming` | bool, default false | Derived at sync (see Synchronization) |
| `is_active` | bool, default true | Availability flag honored by listing + routing |
| `created_at` / `updated_at` | timestamptz | Both now also exposed by `ModelOut` |

`providers`: `id`, unique `name`, `provider_type`, `status`
(`active`/`disabled`), `is_mock`, `priority`, `timeout_seconds`, `base_url`,
`last_synced_at`, timestamps. No secrets are stored on either table.

**Status: VERIFIED** — every required field exists; unknown values remain
NULL by construction (sync only writes non-None values).

## Provider-to-model association

- Every model carries a mandatory `provider_id` FK (`RESTRICT`): **VERIFIED**
- Routing candidates are (model, provider) join rows; execution uses the
  candidate's own provider adapter with the candidate model's name, so a
  model cannot accidentally route to an unrelated provider: **VERIFIED**
- Disabled providers (`status != active`) are filtered out of routing and
  public listing: **VERIFIED**
- Inactive models are filtered (routing raises `model_disabled`; public
  listing excludes them): **VERIFIED**
- Provider configuration is checked before requests
  (`registry.is_registered` + `is_configured`; mock excluded in production):
  **VERIFIED**
- Top Billing and Gemini are the configured providers
  (`TB_API_KEY`, `GEMINI_API_KEY` present): **VERIFIED**
- OpenAI / Anthropic adapters exist and are registered, but with no API keys
  `is_configured()` is false, so they can never serve:
  **NOT CONFIGURED** (optional; catalogue mock entries are dev-only and
  labelled, disabled in production)

## API endpoints

| Endpoint | Auth | Behavior |
|---|---|---|
| `GET /v1/models` | API key with `models:read` scope | Public listing: active models on active providers; mocks hidden in production. Response exposes catalogue fields only (no keys/hashes/secrets). |
| `GET /admin/models` | Super-admin JWT | Full catalogue incl. inactive |
| `POST /admin/models` | Super-admin JWT | Create; unknown provider → 404, duplicate `(provider_id, model_name)` → 409. Accepts capabilities, modalities, `public_model_id`, context/output limits, legacy prices, streaming/active flags (validated: lengths, `gt=0` windows, `ge=0` prices) |
| `PATCH /admin/models/{id}` | Super-admin JWT | Partial update incl. activation toggle; unknown id → 404; `provider_id`/`model_name` intentionally immutable |
| `GET /admin/providers` | Super-admin JWT | Provider roster + `last_synced_at` (no credentials/`base_url` secrets surface beyond provider metadata already modeled) |
| `POST /admin/providers/sync` | Super-admin JWT | Runs Top Billing + Gemini (+ mock in dev) sync; returns per-provider `SyncReportOut` (status, seen/created/updated, sanitized message, `synced_at`) |

All admin endpoints require `require_super_admin` (role from the DB user
record, never token claims); tenant developers get 403, unauthenticated 401.
**Status: VERIFIED** (existing API tests + new field tests).

## Synchronization

- **Sources**: actual provider listings only — Top Billing
  `GET /models` (`list_all_models`, paginated) and Gemini
  `GET /v1beta/models` (`list_models`). No generation requests are made.
- **Validation**: Gemini names are stripped of the `models/` prefix and
  empty names skipped; identifiers are stored verbatim (`model_name`),
  never invented.
- **Preservation (fixed this phase)**: `_upsert_model` previously overwrote
  `is_active` on every sync (reactivating admin-disabled Top Billing models
  and deactivating admin-activated Gemini models), and Top Billing sync
  forced the provider back to `ACTIVE`. Now `is_active`/provider `status`
  are set only at creation and preserved across re-syncs; metadata fields
  update only when the provider reports non-None values; pricing columns
  are never touched; rows are never deleted.
- **Activation policy**: newly listed Top Billing models are created active
  (provider-listed catalogue); newly listed Gemini models are created
  **inactive** until an administrator activates them (safe default — the
  listing includes image/TTS and other non-chat models).
- **Streaming derivation**: Top Billing from the `streaming` capability;
  Gemini from `generateContent` in `supportedGenerationMethods` (live
  verification showed Google never lists `streamGenerateContent` separately;
  the adapter streams via `:streamGenerateContent?alt=sse`, verified in
  Step 6). Previously hardcoded `False`, which would have made synced
  Gemini models unusable for streaming.
- **Errors**: provider failures roll back the whole provider sync and return
  a sanitized `SyncReport(status="error", message=<exception type>)`;
  Gemini without credentials returns `skipped`.
- **Live smoke (2026-12-14, disposable PostgreSQL 16.2, loopback
  `gateway_wallet_test`)**: Top Billing `synced, seen=41, created=41`;
  Gemini `synced, seen=50, created=50`, all created inactive,
  `supports_streaming=True` for 50/50 (all advertise `generateContent`);
  no invented prices (all NULL). Re-sync: `created=0` both; admin-disabled
  Top Billing model + disabled provider preserved; admin-activated Gemini
  model preserved. Mock sync skipped in production mode.

**Status: VERIFIED** for Top Billing and Gemini. OpenAI/Anthropic sync:
**NOT APPLICABLE** (no listing clients wired; only labelled dev mocks).

## Defects found and fixed (with regression tests)

1. **Sync clobbered admin activation state** (`is_active` overwritten per
   sync; Top Billing provider force-reactivated). Fixed + tests:
   `test_top_billing_sync_preserves_admin_deactivation`,
   `test_gemini_sync_preserves_activation_and_derives_streaming`,
   live-smoke preservation checks.
2. **Gemini `supports_streaming` hardcoded false** despite the verified
   streaming adapter. Fixed by deriving from `generateContent` (empirically
   the only signal Google's list API provides) + assertions in sync tests
   and live smoke (50/50).
3. **Catalogue API field gaps**: `ModelOut` omitted `created_at`;
   admin create/update could not set `input_modalities`,
   `output_modalities`, or `public_model_id`. Added (additive, optional
   fields; existing payloads unaffected) + API test
   `test_admin_create_model_with_modalities_and_timestamps`.

No other missing behavior was found; no duplicate catalogue functionality
was created, and no schema migration was needed (all columns already
existed).

## Security checks

- Only super-admins can create/update/sync (401 unauthenticated, 403
  tenant developer/API key): **VERIFIED** by API tests.
- Public listing requires `models:read` API-key scope and exposes only
  catalogue fields (no hashes, keys, `base_url` credentials, or provider
  secrets): **VERIFIED**.
- Invalid/disabled models rejected by routing (`model_not_found` /
  `model_disabled`); unknown providers rejected at create (404) and never
  selected (registry checks): **VERIFIED**.
- Sync is idempotent (second run: `created=0`, row counts unchanged),
  never deletes rows, never writes pricing, and rolls back on provider
  error: **VERIFIED** (tests + live smoke).
- Step 6 provider security unchanged (per-request registry, header-only
  credentials, sanitized errors): **VERIFIED** (unchanged code paths).

## Test results (2026-12-14, Python 3.12 venv)

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Catalogue + routing targeted (`test_catalogue*`, `test_routing`) | 37 | 0 | 0 |
| PostgreSQL wallet concurrency (disposable PG 16.2) | 11 | 0 | 0 |
| Full backend suite (disposable PG configured) | **321** | 0 | 4 |
| Live sync smoke (disposable PG, actual listings) | 6/6 checks | 0 | — |

Full-suite skips: 2 live opt-ins (superseded by approved live verification
in Step 6), 2 Supabase-connection opt-ins (`TEST_DATABASE_URL` unset).
Full suite = 303-test SQLite baseline + 11 PostgreSQL concurrency + 7
regression tests added across this and the preceding fix phases.

## Remaining limitations

- **OpenAI / Anthropic: NOT CONFIGURED** — adapters and registry wiring
  exist; live verification requires API keys. Optional, not Step 7 blockers.
- **Modalities are admin-settable only**: neither provider listing exposes
  input/output modalities, so synced rows keep them NULL (unknown) until an
  administrator sets them. Context/output-token limits likewise remain NULL
  when a provider omits them (Top Billing currently reports them for most
  models; Gemini reports input/output token limits).
- **Gemini models are created inactive by sync** (safe default): an
  administrator must activate intended chat models in each deployment
  (production catalogue currently holds inactive Gemini entries from prior
  syncs; activating them is a production write, deliberately not done here).
  Top Billing models are created active from the provider listing; admins
  can deactivate, and re-sync now preserves that.
- **Public listing vs configured state**: `GET /v1/models` filters on
  model/provider active flags, not on live key configuration; routing is
  the enforcement point that rejects unconfigured providers. Acceptable,
  but listing consumers should not treat presence as a serving guarantee.
- **Legacy catalogue price columns** (`models.input_price/output_price`)
  coexist with versioned `model_prices`; sync never writes either. Billing
  uses `model_prices` exclusively (production has none configured yet —
  tracked in `docs/deployment-readiness.md`, not a Step 7 blocker).
- `provider_metadata` is populated from listings (`owned_by`, `description`)
  and the admin API does not edit it; treated as provider-owned data.

## Completion

Acceptance criteria (Phases 2–7) pass for the configured providers with
test evidence above: **STEP 7 — COMPLETED FOR CONFIGURED PROVIDERS**.
OpenAI/Anthropic remain **OPTIONAL — NOT CONFIGURED**. Production
deployment readiness remains tracked separately in
`docs/deployment-readiness.md` (**UNVERIFIED** items there do not reopen
Step 7).
