# Live Top Billing Verification

Date: 2026-12-15 · Status: **VERIFIED (live provider calls through the gateway)**

Credentials: `TB_API_KEY` was read from `backend/.env` by the running gateway; it is
never printed here. The gateway instance used a **disposable PostgreSQL 16.2**
database (loopback, migrated to head `8f3d2a5b7c9e`, seeded with a ₹100 synthetic
wallet) — production Supabase was not used or modified.

## Pre-flight (free call)

`GET /v1/models` against Top Billing: HTTP 200, authentication succeeded,
request id `tb_req_SVLrAVH3VNgYHUzpwKUEVGjg`, 41 models returned.

## Request 1 — non-streaming chat

`POST /v1/chat/completions` with `max_completion_tokens: 8`, model
`tb-deepseek-v4-flash`, message "Reply with exactly one word: hello".

| Field | Value |
|---|---|
| Gateway request id | `gw_849bb44bcfc24b04ae1e865e6a5e067b` |
| HTTP status | 200 |
| Upstream completion id | `chatcmpl-6ZzEU9Rizt73lZ4n447igkYY` |
| Top Billing request id (recorded) | `tb_req_6ZzEU9Rizt73lZ4n447igkYY` |
| Tokens (input / output / total) | 11 / 1 / 12 |
| Response text | `hello` |
| Developer charge | ₹0.000070 (pricing version 1) |
| Provider cost | ₹0.000014 |
| Billing status | `settled` |

## Request 2 — streaming chat

Same parameters with `"stream": true`.

| Field | Value |
|---|---|
| Gateway request id | `gw_44514f3c4323404cb630f5f23ecab064` |
| HTTP status | 200 |
| SSE chunks | 4, terminated by `[DONE]` |
| Streamed text | `hello` |
| Top Billing request id (recorded) | `tb_req_SvOBMkMuabb0VOsY0JYN1ol8` |
| Tokens (input / output / total) | 11 / 1 / 12 |
| Developer charge | ₹0.000070 (pricing version 1) |
| Provider cost | ₹0.000014 |
| Stream status / billing status | `completed` / `settled` |

`served_model` is stored exactly as the provider returned it (`tb-[redacted]`):
Top Billing masks the served model name in responses. It is not a local
redaction bug.

## Wallet ledger rows (disposable DB)

| Type | Amount (INR) | Reference | Balance before → after |
|---|---|---|---|
| credit | 100.000000 | `live-proof:credit:100` | 0.000000 → 100.000000 |
| reservation | 0.000282 | `gw_1b588e6a…` (gemini attempt, failed) | 100.000000 → 99.999718 |
| release | 0.000282 | `gw_1b588e6a…` | 99.999718 → 100.000000 |
| reservation | 0.000282 | `gw_682cf381…` (gemini stream, failed) | 100.000000 → 99.999718 |
| release | 0.000282 | `gw_682cf381…` | 99.999718 → 100.000000 |
| reservation | 0.000282 | `gw_849bb44b…` (non-streaming) | 100.000000 → 99.999718 |
| settlement | 0.000070 | `gw_849bb44b…` | 99.999718 → 99.999718 |
| release | 0.000212 | `gw_849bb44b…` | 99.999718 → 99.999930 |
| reservation | 0.000282 | `gw_44514f3c…` (streaming) | 99.999930 → 99.999648 |
| settlement | 0.000070 | `gw_44514f3c…` | 99.999648 → 99.999648 |
| release | 0.000212 | `gw_44514f3c…` | 99.999648 → 99.999860 |

Final wallet: **balance ₹99.999860, reserved ₹0.000000** =
₹100 − 2 × ₹0.000070. Ledger and wallet projection agree.

## Failures observed (and handled correctly)

The first model tried, `tb-gemini-3-6-flash`, returned **HTTP 503** from Top
Billing. The gateway mapped it to `502 upstream_server_error`
(`gw_1b588e6a…`, `gw_682cf381…`), and in both cases the reservation was
**released with no charge** (`billing_status=released`, no usage record). One
retry with `tb-deepseek-v4-flash` succeeded, which shows the 503 was
model-specific upstream unavailability, not a gateway defect.

## Compatibility note

The gateway's chat schema accepts `max_completion_tokens`; OpenAI clients that
send the older `max_tokens` field get `422` (`param: max_tokens`). The
playground/API contract uses `max_completion_tokens`.

## Reproduction

1. Disposable PostgreSQL + `alembic upgrade head`.
2. Seed tenant/user/API key, a `top_billing` provider, the TB model, an active
   price version, a routing rule and a funded wallet.
3. Start the gateway with the disposable `DB_*` env and the real `TB_API_KEY`.
4. `POST /v1/chat/completions` (once plain, once `stream: true`) with
   `max_completion_tokens: 8`.
5. Inspect `api_requests`, `usage_records`, `transactions`, `wallets`.

## 2026-12-15 (later): product flow through the OpenAI SDK

Fresh user registered (`sdk-proof-...@example.com`), the wallet received the configured ₹10
sign-up credit, an API key was created, and the OpenAI Python SDK was pointed at the gateway
(`base_url=http://127.0.0.1:8000/v1`):

- model `tb-deepseek-v4-flash`, `max_completion_tokens=16`
- gateway request `gw_6a9bb39f057649c9ac68666d22690a56`, upstream `chatcmpl-CZQ4NjU2GE3WRSB8r8D0ct2z`
- 44 prompt + 12 completion = 56 tokens, content `hello`
- developer charge ₹0.0004, billing `settled`
- ledger: reservation 0.000426 → settlement 0.0004 → release 0.000026
- wallet delta 400 micros == charge 400 micros (exact)

The browser flow (register → onboarding → dashboard) is covered by the Playwright entry-flow spec.
