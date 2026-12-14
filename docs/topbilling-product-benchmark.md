# Top Billing Product Benchmark (independent implementation reference)

Date: 2026-12-14 · Sources: Top Billing public documentation fetched
2026-12-14 (`topbilling.in`, `/docs`, `/docs/api-keys`, `/docs/credits`,
`/docs/rate-limits`, `/docs/request-ids`, `/docs/webhooks`, `/docs/errors`,
`/docs/models`, `/docs/security`, `/docs` index). This document records
**functional capabilities observed in public docs only** — no branding,
copy, code, design assets, pricing values, financial policies (GST,
bonuses, transfers), or private implementation details were copied. All
implementation here is original work on the existing gateway architecture.

Statuses: Exists · Partially exists · Missing · Implemented in this phase ·
Verified · Requires later UI work · Requires external configuration.

## Parity matrix

| Reference area | Top Billing documented capability | This platform (after this phase) | Status |
|---|---|---|---|
| Unified API | Chat Completions, Responses, Messages (Anthropic-compatible), Embeddings, `GET /v1/models`; one key/balance for all | Chat Completions ✓; **Responses ✓ (new)**; **Messages ✓ (new, incl. `x-api-key`)**; Embeddings ✗ (no adapter support — honestly absent); Models ✓ | Partially exists → **Implemented in this phase** (Responses/Messages); Embeddings Missing |
| API keys | Per-project keys, one-time display, revoke ≤1s, expiry (IST end-of-day), IP allowlist ≤50 CIDR (`403 ip_not_allowed`), last-used, per-key rate limits | Hash-only storage, one-time display, tenant-scoped CRUD, revocation (DB-checked per request), expiry enforced, **IP allowlist + per-key spend caps added**; last_used tracked; key-level RPM via global per-key limiter (per-key configurable RPM column not added) | Exists → IP/caps **Implemented in this phase**; per-key RPM config Partially exists |
| Projects | Project-scoped keys/wallets/caps | Tenant = project/billing scope (existing architecture reused; no duplicate project tables) | Exists (tenant-scoped) |
| Models | Verified capabilities (`chat/streaming/tool_calling/vision/reasoning/prompt_caching/token_counting`), stable `tb-…` IDs, capability-filtered discovery, `400 capability_not_supported` with `param` | Discovery with **capability/streaming filters + description (new)**; capability rejection for vision/tools **400 capability_not_supported before reservation (new)**; unknown values NULL, sync preserves activation (Step 7) | Exists → filters/capability errors **Implemented in this phase** |
| Playground readiness | Dashboard playground | API testability via documented endpoints + real OpenAI/Anthropic SDKs verified in tests; no UI in this phase | Requires later UI work |
| Credits | Prepaid INR balance, top-ups (UPI/cards/netbanking), GST-inclusive checkout, bonuses/transfers (policy), reservation+settlement on reported tokens | Prepaid wallet + Razorpay top-ups (mocked-sandbox verified; **live sandbox pending merchant test keys**); GST/bonus/transfer policies **not copied** (require approved accounting policy) | Partially exists → payments Implemented in this phase, live Requires external configuration |
| Billing | Estimate reservation → settle on reported tokens → release unused; missing usage → not charged + reconciliation | Identical shape (Step 10) incl. 1.20 safety margin, held-for-reconciliation on ambiguity | Exists (verified) |
| Spend controls | Per-key daily/monthly caps, per-session cap (header-identified), per-project monthly cap; charged + reserved count; `402 spend_limit_reached`; 80% email + `tb-spend-warning` header; caps visible in usage | **Per-key daily/monthly + tenant monthly caps implemented** (reservation-aware under wallet lock, IST periods, `402 spend_limit_reached`, `X-Spend-Warning` header at ≥80%); session cap **not** enforced (no reliable session identity in our clients — documented); email warnings via existing alert dispatcher rules | Implemented in this phase (key/project); session cap Missing (documented) |
| Usage | Dashboard per-request tokens/charge/status | Step 9 analytics + **per-request inspection endpoint (new)** linking request↔usage↔ledger; per-key filter added | Exists → inspection Implemented in this phase |
| Request tracing | `x-request-id` on every response + error bodies; same id on usage/reservation/ledger; searchable | `X-Request-Id` + `X-Gateway-Request-Id` on all responses; `request_id` in error bodies (new); same gateway id across records; inspection endpoint (new) | Exists → parity completed this phase |
| Rate limits | Per-key RPM (600/min default), per-project TPM (2M/min) + 64 concurrent streams; `x-ratelimit-*` headers, `retry-after` | Distributed-capable limiter (memory or Redis), 429 + `Retry-After` + `X-RateLimit-*`; defaults are our own workload-based values (300/key/min etc.), **not copied**; token-per-minute and concurrent-stream project limits not implemented | Partially exists (documented gap) |
| Webhooks | Standard Webhooks (signed, `webhook-id/timestamp/signature`, 5-min freshness), events incl. `balance.low`, `spend_cap.warning`, `payment.*`, `key.*`; retries then disable | Outgoing tenant webhooks **implemented this phase**: HMAC-signed (`X-Webhook-*`), bounded retries, delivery records, dedup; events: `wallet.credited`, `wallet.low_balance`, `api_key.revoked`, `spend_cap.reached`, `reconciliation.required`. Invoice/project-archived events N/A (no invoicing/projects UI) | Implemented in this phase (own signing scheme, documented) |
| SDKs | Python/Node/cURL/OpenAI/Anthropic SDK pages, Claude Code/Codex integrations | Raw-HTTP shapes verified with **real `openai` and `anthropic` Python SDKs in tests** (chat, responses, messages); Claude Code/Codex protocol shapes supported via Messages/Responses endpoints but those clients themselves not tested here | Exists → SDK-verified (Python) this phase; CLI integrations UNVERIFIED |
| Status | Public status page | `/health/live`, `/health/ready`, `/metrics`, operations endpoints (internal); public status page is later UI/hosting work | Partially exists |
| Security | Peppered key hashes, ≤1s revocation, secrets in managed store only, logs without keys/prompts, append-only money ledgers, TLS/HSTS/CSP, admin MFA + dual approval for role changes | Hash-only keys (SHA-256), DB-checked revocation/expiry/IP, redacted structured logs, append-only ledger, security headers + opt-in HSTS; **MFA/dual-control admin not implemented** (documented gap); secrets via env/secret manager | Partially exists (MFA gap documented) |
| Errors/Idempotency | Endpoint-shaped errors always with `request_id`; `Idempotency-Key` replay within 24h returns stored response, not charged twice | Sanitized endpoint-shaped errors now include `request_id`; **full response-replay idempotency not implemented** (gateway idempotency today = wallet/ledger-level duplicate protection + client key plumbing; response replay is a documented gap) | Partially exists |

## 2. Existing functionality in this platform (pre-phase baseline)

Steps 6–10 (adapters, catalogue, routing/fallback, analytics, wallet/
reservation/settlement, reconciliation, Razorpay payments) and Step 11
reliability (health, metrics, alerting interface, per-process rate
limiting) — see `docs/step-10-prepaid-wallet-billing.md` and
`docs/step-11-reliability-monitoring.md`.

## 3. Missing or incomplete functionality found

Embeddings endpoint; tool calling end-to-end; per-key configurable RPM
values; token-per-minute + concurrent-stream project limits; session
spend caps; response-replay idempotency semantics; spend-cap/usage
self-service visibility for keys (admin analytics has `api_key_id`
filter; tenant usage endpoint can be added later); admin MFA/dual
approval; public status page; GST/invoicing/bonus/transfer policies
(deliberately not copied — require approved accounting policy).

## 4. Required improvements implemented in this phase

Responses API + Anthropic Messages API (streaming included); capability
pre-checks (`400 capability_not_supported`, vision/tools); `x-request-id`
header + error-body request ids; model discovery filters + description;
per-key daily/monthly and tenant monthly spend caps (reservation-aware,
`402 spend_limit_reached`, `X-Spend-Warning`); API-key IP allowlist;
request inspection API; per-key analytics filter; outgoing signed
webhooks with delivery records; low-balance alert rule + tenant event.

## 5. Dependencies

None for the benchmark itself. Implementation dependencies added earlier:
`redis==6.4.0` (runtime, optional via `REDIS_URL`), `openai`/`anthropic`
(dev-only, SDK verification). No Top Billing code/assets/pricing copied.

## 6. Verification method

Official-docs fetch (2026-12-14) → gap audit against code → implementation
→ automated tests (mocked transports, real SDKs, disposable PostgreSQL,
real Redis 8.12.2 + Prometheus 3.17.0 staging binaries). Live Top Billing
*provider* calls were already verified in Steps 6–7; no new paid calls in
this phase. Razorpay live sandbox remains blocked on merchant test keys.

## 7. Priority

Implemented first: protocol parity (Responses/Messages), capability
errors, request tracing, spend caps, IP allowlist, outgoing webhooks.
Deferred with documented rationale: embeddings (needs adapter work),
tool calling (needs adapter/tool-result plumbing), response replay,
TPM/concurrent-stream project limits, session caps, MFA — each is a
separate evaluated step, not silently claimed.

## 8. Remaining limitations

See parity matrix rows marked Partially/Missing and
`docs/pre-hosting-completion-report.md`. Nothing here claims Top Billing
feature parity completeness or production readiness.
