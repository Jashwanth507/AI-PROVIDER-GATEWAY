# Provider Adapters

The gateway talks to AI providers through one interface, so the HTTP API,
billing and usage recording do not depend on a specific vendor.

## Architecture

```
POST /v1/chat/completions
        │
        ▼
app/services/chat_gateway.py      # orchestration, recording, response normalization
        │
        ▼
app/providers/registry.py         # ProviderRegistry (per-request instance)
        │
        ▼
app/providers/topbilling.py       # selected adapter (DEFAULT_PROVIDER)
        │
        ▼
app/integrations/top_billing/client.py   # existing Top Billing HTTP client
```

`get_provider_registry()` (`app/providers/dependencies.py`) builds the registry
per request and injects the shared Top Billing client. There is no global
mutable registry, so tests cannot leak registrations into each other.

## Common interface

`app/providers/base.py` defines:

- `BaseProvider` with `provider_name`, `provider_kind` (`live`/`mock`),
  `supports_streaming`, `is_configured()` and `async generate(request)`.
- `ProviderRequest`: `model`, `messages`, `temperature`,
  `max_completion_tokens`, `stream`, `idempotency_key`.
- `ProviderResponse`: `id`, `model`, `choices`, `usage`, `provider`,
  `upstream_request_id`, `finish_reason`, `created`, `metadata`.

Adapters must preserve the provider-reported model and token usage. They never
replace the served model with the requested one.

## Registry

`ProviderRegistry`:

- `register(provider)` / `register(provider, replace=True)` (tests only)
- `get(name)` – raises `UnknownProviderError`
- `is_registered`, `is_configured`, `available`, `names`, `describe`

Duplicate registration raises `DuplicateProviderError`. LIVE and MOCK
adapters are distinguished by `provider_kind` and by the response `provider`
label.

## Adapters

| Provider | Registry name | Kind | Status | Streaming |
|---|---|---|---|---|
| Top Billing | `top_billing` | LIVE | Real integration (existing client) | Yes, incremental SSE |
| Gemini | `gemini` | LIVE | Adapter implemented; live only when `GEMINI_API_KEY` is set | Yes (mocked tests; not live-verified) |
| OpenAI | `openai` | LIVE | Real adapter; unconfigured without `OPENAI_API_KEY` | Yes |
| Anthropic | `anthropic` | LIVE | Real adapter; unconfigured without `ANTHROPIC_API_KEY` | Yes |

### Top Billing (real)

`app/providers/topbilling.py` wraps the existing `TopBillingClient`:

- Reuses Bearer auth, TLS verification, timeouts, schemas and error classes.
- Maps `ProviderRequest` to the existing OpenAI-compatible request.
- Maps the result to `ProviderResponse`, preserving completion id, served
  model, finish reason, token usage, upstream request id and rate-limit
  metadata.
- Translates Top Billing errors into provider-neutral errors (see below).
- Credential: `TB_API_KEY` (SecretStr, backend only).

### Gemini

`app/providers/gemini.py` implements the official Generative Language REST
call: `POST {GEMINI_BASE_URL}/models/{model}:generateContent` with the
`x-goog-api-key` header (the key is never placed in the URL). It supports text
content only and maps `usageMetadata` into common usage. If `GEMINI_API_KEY` is
absent, `is_configured()` is false and `generate()` raises
`ProviderNotConfigured`.

Gemini was **not called live** in this step, and there is no model-to-provider
mapping for it yet. It is not claimed as a verified live integration.

### OpenAI and Anthropic (real adapters)

Both implement the live HTTP APIs with `httpx`:

- OpenAI: `POST /v1/chat/completions`, Bearer auth, non-streaming and SSE
  streaming with `stream_options.include_usage`.
- Anthropic: `POST /v1/messages`, `x-api-key` + `anthropic-version`,
  non-streaming and Messages streaming (`message_start`,
  `content_block_delta`, `message_delta`, `message_stop`).

They are **unconfigured** until their API keys exist and then fail with a
clear `ProviderNotConfigured` error. Mocked tests use `httpx.MockTransport`;
no live call was made in this step.

### Mock providers (explicit testing only)

`MockProvider` and its subclasses remain available for explicit tests:
deterministic output, `provider` labelled `*_mock`, `metadata.mock = "true"`,
no network, no fabricated usage, and disabled when `APP_ENV=production`. They
are never registered as production fallbacks.

## Error handling

Common exceptions in `app/providers/errors.py`:

`ProviderNotConfigured`, `ProviderAuthenticationError`,
`ProviderRateLimitError`, `ProviderTimeoutError`,
`ProviderUnavailableError`, `ProviderInvalidRequest`,
`ProviderModelNotFound`, `ProviderResponseError`.

The gateway maps them to OpenAI-style HTTP errors:

| Provider error | HTTP | Gateway code |
|---|---|---|
| `ProviderNotConfigured` | 503 | `upstream_not_configured` |
| `ProviderAuthenticationError` | 502 | `upstream_authentication_error` / `upstream_permission_error` |
| `ProviderRateLimitError` | 503 (+ `Retry-After`) | `upstream_rate_limit` |
| `ProviderTimeoutError` | 504 | `upstream_timeout` |
| `ProviderModelNotFound` | 400 | `model_not_found` |
| `ProviderInvalidRequest` | 400 | `upstream_invalid_request` |
| `ProviderUnavailableError` | 502 | `upstream_*` |
| `ProviderResponseError` | 502 | `upstream_invalid_response` |

Upstream credential failures are never reported as the developer's 401.

## Adding a provider

1. Implement `BaseProvider` in `app/providers/<name>.py` (set
   `provider_name`, `provider_kind`, `supports_streaming`, `is_configured`).
2. Add its credentials to `Settings` as `SecretStr` with no default secret.
3. Register it in `get_provider_registry()`.
4. Add mocked tests (never live by default) and update this document.
5. Only mark it LIVE after an actual verified request.

## Running adapter tests

```powershell
cd ai-provider-gateway/backend
.\.venv\Scripts\Activate.ps1
python -m pytest tests/test_providers.py tests/test_top_billing_provider.py tests/test_gemini_provider.py
```

All tests use mocked HTTP or in-process mocks; none make paid provider calls.
