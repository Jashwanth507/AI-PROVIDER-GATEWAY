"""In-process fixed-window rate limiting.

**Single-process limitation (explicit):** counters live in this process's
memory. With multiple uvicorn workers or instances, each process enforces
the limit independently, so the effective global limit is
``limit x processes``. This is *per-process* protection against abuse and
noisy neighbors, not distributed limiting. A shared backend (e.g. Redis)
is required for exact cross-instance enforcement and is intentionally not
introduced here: the current deployment model is a single app process
(amortized assessment: revisit when scaling out — see
docs/step-11-reliability-monitoring.md).

Identities are dimensions, never raw credentials: API keys are hashed,
JWT subjects (user ids) are used as-is, otherwise the client IP.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time

WINDOW_SECONDS = 60


class RateLimiter:
    """Thread-safe fixed-window counter keyed by (dimension, identity)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], tuple[int, int]] = {}

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(
        self,
        dimension: str,
        identity: str,
        limit: int,
        *,
        now: float | None = None,
    ) -> tuple[bool, int, int]:
        """Return (allowed, retry_after_seconds, remaining)."""
        if limit <= 0:
            return True, 0, 0
        now = time.monotonic() if now is None else now
        window = int(now // WINDOW_SECONDS)
        key = (dimension, identity)
        with self._lock:
            if len(self._buckets) > 10000:
                self._buckets = {
                    k: v for k, v in self._buckets.items() if v[0] == window
                }
            current_window, count = self._buckets.get(key, (window, 0))
            if current_window != window:
                current_window, count = window, 0
            if count >= limit:
                retry_after = int((window + 1) * WINDOW_SECONDS - now) or 1
                self._buckets[key] = (current_window, count)
                return False, retry_after, 0
            count += 1
            self._buckets[key] = (current_window, count)
            return True, 0, max(0, limit - count)


limiter = RateLimiter()


def hash_identity(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def jwt_subject_unverified(token: str) -> str | None:
    """Best-effort subject extraction for rate-limit identity only.

    This makes no authentication decision; it only buckets traffic by user.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except Exception:
        return None
    subject = payload.get("sub")
    return str(subject) if subject else None


def identity_for(authorization: str | None, client_ip: str) -> tuple[str, str]:
    """Classify a request into a rate-limit dimension + identity."""
    if authorization:
        scheme, _, credential = authorization.partition(" ")
        if scheme.lower() == "bearer" and credential:
            if credential.startswith("aig_live_"):
                return "key", hash_identity(credential)
            subject = jwt_subject_unverified(credential)
            if subject:
                return "user", subject
    return "ip", client_ip


# ---------------------------------------------------------------------------
# Distributed (Redis) store — used only when REDIS_URL is configured.
# ---------------------------------------------------------------------------

from app.core.config import settings as _settings  # noqa: E402

_rejections: dict[str, int] = {}
_rejections_lock = threading.Lock()
_store_failures = 0
_store_up_cached = True
_redis_client = None
_redis_client_url: str | None = None


def record_rejection(dimension: str) -> None:
    with _rejections_lock:
        _rejections[dimension] = _rejections.get(dimension, 0) + 1


def rejection_counts() -> dict[str, int]:
    with _rejections_lock:
        return dict(_rejections)


def store_failure_count() -> int:
    return _store_failures


def store_up_cached() -> bool:
    return _store_up_cached


def _get_redis_client():
    global _redis_client, _redis_client_url
    url = _settings.redis_url
    if _redis_client is None or _redis_client_url != url:
        import redis.asyncio as aioredis

        _redis_client = aioredis.from_url(
            url, socket_connect_timeout=2.0, socket_timeout=2.0
        )
        _redis_client_url = url
    return _redis_client


class RedisRateLimiter:
    """Fixed-window limiter over a shared Redis (multi-worker safe)."""

    def __init__(self, client) -> None:
        self._client = client

    async def check(self, dimension: str, identity: str, limit: int):
        if limit <= 0:
            return True, 0, 0
        now = time.time()
        window = int(now // WINDOW_SECONDS)
        key = f"rl:{dimension}:{hash_identity(identity)}:{window}"
        count = await self._client.incr(key)
        if count == 1:
            await self._client.expire(key, WINDOW_SECONDS)
        if count > limit:
            retry_after = int((window + 1) * WINDOW_SECONDS - now) or 1
            return False, retry_after, 0
        return True, 0, max(0, limit - int(count))


async def check_rate(dimension: str, identity: str, limit: int):
    """Async facade: Redis when configured, else in-memory.

    Raises on store failure so the middleware can apply the configured
    failure policy explicitly.
    """
    global _store_up_cached, _store_failures
    if not _settings.redis_url:
        return limiter.check(dimension, identity, limit)
    try:
        result = await RedisRateLimiter(_get_redis_client()).check(
            dimension, identity, limit
        )
    except Exception:
        _store_failures += 1
        _store_up_cached = False
        raise
    _store_up_cached = True
    return result

