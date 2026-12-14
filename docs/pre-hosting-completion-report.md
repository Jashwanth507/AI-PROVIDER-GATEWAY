# Pre-Hosting Completion Report

Date: 2026-12-14 · Classification: **LOCAL INFRASTRUCTURE VERIFIED —
EXTERNAL SERVICES PENDING**

## Implemented in this phase

- **Unified API parity**: OpenAI Responses API (`POST /v1/responses`,
  streaming included) and Anthropic Messages API (`POST /v1/messages`,
  `x-api-key` or Bearer auth, streaming SSE translated) on the existing
  gateway pipeline; **real OpenAI + Anthropic Python SDKs verified in
  tests** (chat, responses, messages). Embeddings and tool calling are
  honestly absent (no adapter support; tools rejected with
  `400 capability_not_supported` before reservation).
- **Capability validation**: vision requests require the model's verified
  `vision` capability; tools rejected pre-reservation — no silent ignores
  in the chat path.
- **Spend controls**: per-key daily/monthly caps + tenant monthly cap,
  enforced reservation-aware inside the wallet lock (settled + in-flight
  holds, IST calendar periods, concurrent-safe: unclaimed non-streaming
  holds counted conservatively), `402 spend_limit_reached`,
  `X-Spend-Warning` header at ≥80% (configurable), low-balance alert rule
  and tenant event. Session caps not enforced (no reliable session
  identity in our clients — documented).
- **API-key security**: expiry (existing), **IP allowlist** (≤50
  IP/CIDR, `403 ip_not_allowed`, proxy-trust opt-in), caps fields on
  create/response, revocation remains DB-checked per request.
- **Request tracing**: `X-Request-Id` alias + `request_id` in error
  bodies; `GET /v1/requests/{id}` tenant-scoped inspection linking
  request ↔ usage ↔ ledger.
- **Model discovery**: `capability`/`streaming` filters +
  `description` on `GET /v1/models`; pricing readiness now includes
  per-token prices, effective time, last-verified (version creation).
- **Outgoing webhooks**: tenant endpoints (secret once), HMAC-signed
  delivery with bounded retries, dedup keys, delivery records; events
  `wallet.credited`, `api_key.revoked`, `spend_cap.reached`,
  `wallet.low_balance`, `reconciliation.required`.
- **Pre-hosting infra**: `compose.prehosting.yml`, `backend/Dockerfile`,
  `.env.staging.example`, `scripts/prehosting_*.ps1`.

## Verified (evidence)

- Full suite: **392 passed, 0 failed, 4 skipped** (disposable PG 16.2,
  incl. 11 concurrency + pool-exhaustion tests); targeted protocol/SDK/
  payments/reliability runs green throughout.
- **Real Redis 8.12.2** (community Windows build, SHA-256 matched the
  publisher digest): auth required (wrong password rejected),
  INCRBY/EXPIRE/TTL via redis-py, BGSAVE issued.
- **Two-worker staging**: shared counters across processes
  (5 allowed → 429s), Redis restart reconnect, outage policy
  (gateway open-degrade 200 / auth fail-closed 429), alert delivered to
  local receiver, metrics token auth, JSON logs correlated, real
  Prometheus 3.17.0 target UP with `gateway_db_up=1`.
- Migrations: empty→head (incl. payments `7c1a9e2b4d6f` and spend-cap/
  webhook `8f3d2a5b7c9e`), downgrade −1, upgrade→head on disposable PG.
- Production read-only snapshot: revision `d1777fae1e0b`, PG 17.12,
  `wal_level=logical`, `archive_mode=on`, pricing readiness 0/43 ready.

## Blocked by missing external access (exact operator actions)

Operator guide: `docs/pre-hosting-operator-guide.md`. In short:
Razorpay **test-mode** keys + webhook (live sandbox unverified);
Supabase **staging project** creation + pooler verification + backup
restore rehearsal (dashboard access); production Redis instance;
production alert receiver; Prometheus server deployment; domain/TLS/
hosting; approved price sheet + production activation; production
migration approval. No Docker on this machine, so the Compose stack is
**UNVERIFIED** by execution (YAML/config only).

## Classification rationale

Option 2 of 5 — **LOCAL INFRASTRUCTURE VERIFIED — EXTERNAL SERVICES
PENDING** — because: (1) no Razorpay credentials exist here, so genuine
test-mode verification was impossible; (2) no Supabase staging project or
management access exists, so pooler/staging/backup verification could not
run against the real platform; (3) production Redis/alert/Prometheus
destinations are operator-provisioned services, verified only against
local equivalents. Everything verifiable locally/disposably was
implemented and verified; nothing external was claimed.
