"""In-process provider health tracking and a simple circuit breaker.

State is per process (documented limitation): with multiple workers each has
its own breaker. It is intentionally cheap and never sends probe requests by
itself; the next real request acts as the probe in HALF_OPEN.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreaker:
    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    half_open_max_calls: int = 1

    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    half_open_calls: int = 0
    opened_at: float | None = None
    last_success_at: float | None = None
    last_failure_at: float | None = None
    last_latency_ms: int | None = None
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    def allow_request(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            if self.state is CircuitState.OPEN:
                if self.opened_at is None or now - self.opened_at >= self.recovery_timeout:
                    self.state = CircuitState.HALF_OPEN
                    self.half_open_calls = 0
                else:
                    return False

            if self.state is CircuitState.HALF_OPEN:
                if self.half_open_calls >= self.half_open_max_calls:
                    return False
                self.half_open_calls += 1

            return True

    def record_success(
        self, *, now: float | None = None, latency_ms: int | None = None
    ) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self.state = CircuitState.CLOSED
            self.consecutive_failures = 0
            self.half_open_calls = 0
            self.opened_at = None
            self.last_success_at = now
            if latency_ms is not None:
                self.last_latency_ms = latency_ms

    def record_failure(
        self, *, now: float | None = None, latency_ms: int | None = None
    ) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self.consecutive_failures += 1
            self.last_failure_at = now
            if latency_ms is not None:
                self.last_latency_ms = latency_ms

            if (
                self.state is CircuitState.HALF_OPEN
                or self.consecutive_failures >= self.failure_threshold
            ):
                self.state = CircuitState.OPEN
                self.opened_at = now
                self.half_open_calls = 0

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "state": self.state.value,
                "consecutive_failures": self.consecutive_failures,
                "last_success_at": self.last_success_at,
                "last_failure_at": self.last_failure_at,
                "last_latency_ms": self.last_latency_ms,
            }


@dataclass
class CircuitBreakerRegistry:
    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    half_open_max_calls: int = 1
    _breakers: dict[str, CircuitBreaker] = field(default_factory=dict)
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    def get(self, provider_name: str) -> CircuitBreaker:
        with self._lock:
            if provider_name not in self._breakers:
                self._breakers[provider_name] = CircuitBreaker(
                    failure_threshold=self.failure_threshold,
                    recovery_timeout=self.recovery_timeout,
                    half_open_max_calls=self.half_open_max_calls,
                )
            return self._breakers[provider_name]

    def snapshot(self) -> dict[str, dict[str, object]]:
        with self._lock:
            items = list(self._breakers.items())
        return {
            name: breaker.snapshot()
            for name, breaker in sorted(items)
        }

    def reset(self) -> None:
        with self._lock:
            self._breakers.clear()
