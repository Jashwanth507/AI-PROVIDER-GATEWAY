# SPEC — AI Provider Gateway (Buildathon Problem Statement)

Source: official Top Billing Buildathon brief (provided 2026-12-15). This file
records the problem statement verbatim in substance; implementation status is
tracked in `docs/complete-project-re-audit-report.md` and
`docs/frontend-api-contract.md`.

## Problem statement

Develop a production-oriented, multi-provider AI API gateway that allows
developers to access different AI models through a unified API.

The platform should abstract provider-specific integrations and offer
centralized model management, intelligent routing, usage tracking,
authentication, and prepaid billing.

### A. Unified API Layer

- Provide a standardized API interface for accessing multiple AI models.
- Support request and response normalization.
- Implement streaming responses where applicable.

### B. Provider Integration

- Integrate with the Top Billing API.
- Design an adapter-based architecture for multiple AI providers.
- Other provider integrations may be mocked if credentials are unavailable.

### C. Model Catalogue & Management

- Maintain a model catalogue.
- Support provider and model identification.
- Implement model availability and configuration management.

### D. Intelligent Routing

- Implement a routing mechanism to select appropriate models/providers.
- Consider configurable routing strategies and provider availability.
- Handle provider failures and fallback scenarios.

### E. Usage Metering & Billing

- Track token consumption and API usage.
- Calculate usage costs accurately.
- Maintain transaction and billing records.

### F. Prepaid Wallet System

- Implement wallet balance management.
- Deduct credits based on API consumption.
- Handle insufficient balance and transaction failures.

### G. Authentication & Multi-Tenancy

- Implement API key-based authentication.
- Maintain user/tenant-level usage isolation.
- Protect sensitive credentials and API operations.

### H. Reliability & Observability

- Handle API errors, timeouts, and provider failures.
- Implement appropriate logging and monitoring.
- Ensure reliable request processing and billing consistency.

### I. Developer Experience

- Provide a usable developer interface or dashboard.
- Include API documentation and clear usage information.
- Write meaningful tests and setup documentation.

You are expected to make reasonable architectural decisions and prioritize a
working, reliable implementation over simply completing a large number of
features.

## Top Billing integration & credits

Each candidate receives individual Top Billing API credentials and ₹1,000 in
wallet credits for testing and development. **Live integration with Top
Billing is mandatory.** Other AI provider integrations may use mocked adapters
when live credentials are unavailable. Credentials are shared separately and
must stay confidential.

## Buildathon schedule

- Day 1: 2026-12-14 (development window closes 7:00 PM)
- Day 2: 2026-12-15 (final submission deadline **7:00 PM IST**)
- Total active development time: 19.5 hours.

## Rules & guidelines (summary)

Individual challenge; no collaboration or external human assistance; AI coding
assistants, IDEs, frameworks, libraries and documentation are permitted; all
development within the official windows; use individually assigned Top Billing
credentials; final submission must represent the candidate's own
implementation; project must be executable and evaluable.

## Evaluation criteria

| Category | Weight |
|---|---|
| Architecture & Engineering | 20% |
| Backend & API Implementation | 20% |
| Billing Accuracy | 15% |
| Intelligent Routing | 15% |
| Security & Multi-Tenancy | 10% |
| Reliability & Concurrency | 10% |
| Frontend & User Experience | 5% |
| Testing & Documentation | 5% |

## Final submission must include

Complete source code; README with setup and execution instructions;
architecture and implementation documentation; API documentation; relevant
test cases and results; environment configuration instructions without
exposing secrets; repository access for evaluation. Deadline: 2026-12-15,
7:00 PM IST.

## Implementation status (this repository)

| Requirement | Status | Where |
|---|---|---|
| A. Unified API (chat, responses, messages, streaming) | IMPLEMENTED + VERIFIED | `docs/unified-api.md`, `docs/streaming.md` |
| B. Provider adapters + live Top Billing | IMPLEMENTED; live proof in `docs/live-topbilling-verification.md` | `docs/provider-adapters.md` |
| C. Model catalogue | IMPLEMENTED + VERIFIED | `docs/step-7-model-catalogue.md` |
| D. Intelligent routing + fallback + circuit breaker | IMPLEMENTED + VERIFIED | `docs/step-8-intelligent-routing.md` |
| E. Usage metering & billing | IMPLEMENTED + VERIFIED | `docs/step-9-usage-analytics-observability.md` |
| F. Prepaid wallet | IMPLEMENTED + VERIFIED | `docs/step-10-prepaid-wallet-billing.md` |
| G. Auth & multi-tenancy | IMPLEMENTED + VERIFIED | `docs/authentication.md`, `docs/database-architecture.md` |
| H. Reliability & observability | IMPLEMENTED + VERIFIED | `docs/step-11-reliability-monitoring.md` |
| I. Developer experience | Backend docs complete; frontend in progress | `docs/frontend-api-contract.md`, `frontend/` |
