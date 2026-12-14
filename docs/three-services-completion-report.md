# Three External Services (Razorpay / Redis / Alert Webhook) — Completion Report

Date: 2026-12-15 · Companion: `docs/three-external-services-audit.md`

**Summary classification:**

| Service | Status |
|---|---|
| Redis distributed rate limiting | **VERIFIED locally** (real Redis 8.12.2, ACL user, 2 workers, 19/19 staging checks) — production/managed Redis remains operator-provisioned |
| Alert webhook | **Dispatcher VERIFIED** (delivery, bounded retry, recovery) to a local receiver; **external destination PENDING** (no real URL exists in this environment) |
| Razorpay | **EXTERNALLY BLOCKED** — no Test-Mode credentials; unconfigured path verified fail-closed (503). Mocked-sandbox tests: 9 passing. No live sandbox claim. |

## Staging environment used (disposable, loopback only)

- PostgreSQL 16.2 (embedded pgserver, database `gateway_three_test`,
  migrated to head `8f3d2a5b7c9e`) — **not** the production Supabase project.
- Redis 8.12.2 (Windows msys2 build, SHA-256 previously matched the
  publisher digest), `127.0.0.1:16379`, `appendonly yes`, ACL:
  `user default off`, `user gateway on >*** ~rl:* +ping +incr +incrby +expire +ttl`.
- Two uvicorn workers (ports 18001/18002) sharing the same Redis + PG.
- Local alert receiver `127.0.0.1:18099` (controllable 200/500 responses).
- All resources torn down after the run; no listeners left; temp data deleted.

## Executed checks (final run: 19/19 PASS)

| # | Check | Result |
|---|---|---|
| 1 | Alert receiver started (LOCAL only) | PASS |
| 2 | Redis started with ACL user | PASS |
| 3 | Wrong Redis password rejected (`AuthenticationError`) | PASS |
| 4 | Unauthenticated Redis rejected (`AuthenticationError`) | PASS |
| 5 | INCR/EXPIRE/TTL as restricted user | PASS (`incr=2 ttl=60`) |
| 6 | ACL denies FLUSHALL (`NoPermissionError`) | PASS |
| 7 | Both workers ready (staging PG + Redis env) | PASS |
| 8 | **Shared limit across workers**: `[401×5, 429, 429]` with limit 5 over 2 workers | PASS |
| 9 | `Retry-After` header present on 429 | PASS |
| 10 | `/metrics` shows `gateway_rate_limit_store_up{backend="redis"} 1` | PASS |
| 11 | Register + login on staging DB | PASS (`register=409` on rerun, `login=200`) |
| 12 | Test alert delivered to local receiver | PASS (`receiver_hits_delta=1`) |
| 13 | Bounded retry on receiver failure | PASS (`attempts=2`, `delivered=false`, 2 hits) |
| 14 | Alert recovers after failure | PASS |
| 15 | Razorpay unconfigured webhook fails closed | PASS (`503 payment_not_configured`) |
| 16 | Redis outage: gateway degrades open | PASS (no 429 on `/v1/models`) |
| 17 | Redis outage: auth fails closed | PASS (`/auth/login` → 429) |
| 18 | Redis restart reconnects | PASS |
| 19 | Post-restart requests + `store_up=1` | PASS (see finding below) |

## Findings from this verification

1. **ACL must include `INCRBY`**: redis-py (and therefore the limiter) sends
   `INCRBY key 1`, not `INCR`. A restricted Redis user needs
   `+incrby` in addition to `+ping +expire`. Operator note added to the
   provisioning steps.
2. **One fail-open request after a Redis restart**: a worker holding a
   stale pooled connection fails open on its first command after the
   restart (documented policy), then reconnects and reports
   `store_up=1`. No 429s, no crash; recovery observed on the next request.
3. Windows msys2 Redis requires the config file passed **relative to the
   working directory** (absolute `C:\...` paths are misinterpreted as
   cygwin paths).

## Not performed (blocked, honest)

- **Razorpay Test-Mode sandbox flow** (checkout → real signed webhook →
  wallet credit once): no merchant test credentials exist here and no
  HTTPS tunnel tooling is installed. Dashboard steps remain in
  `docs/three-external-services-audit.md` §5. Live Mode never used.
- **External alert delivery**: no real Slack/Discord/Teams/generic HTTPS
  webhook URL exists here. The local receiver verifies dispatcher
  behavior only and is **not** claimed as an external integration.
- **Docker Compose stack execution**: Docker is not installed on this
  machine (configs validated only).

## Security notes

No secrets printed or committed; staging env files gitignored; Redis
loopback-only with auth + ACL; alert payloads contain no secrets,
amounts, or tenant ids; production database never touched in this work.
