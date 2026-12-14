"""Read-only staging checks for Redis + alert/razorpay config presence.

Reads REDIS_URL / ALERT_WEBHOOK_URL / RAZORPAY_* from process environment
(set by three_services_check.ps1 from backend/.env.staging). Never prints
secret values or connection strings. Exit 0 only if Redis (when configured)
answers PING and a probe INCR/EXPIRE/TTL works; unconfigured services are
reported as MISSING, not as success.
"""

import os
import sys


def present(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def main() -> int:
    failures = 0

    razor = all(present(n) for n in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"))
    print(f"[razorpay] configured={razor} (test-mode keys expected; live sandbox unverified without them)")
    if not razor:
        failures += 1

    alert = present("ALERT_WEBHOOK_URL")
    print(f"[alert] configured={alert} (destination URL never printed)")
    if not alert:
        failures += 1

    redis_url = os.environ.get("REDIS_URL", "").strip()
    if not redis_url:
        print("[redis] configured=False (in-memory limiter would be used; NOT distributed)")
        return 1
    print("[redis] configured=True (URL never printed)")
    try:
        import redis  # sync client for a one-shot probe

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=3, socket_timeout=3)
        client.ping()
        key = "rl:probe:three-services-check"
        client.incr(key)
        client.expire(key, 60)
        ttl = client.ttl(key)
        # No DEL: probe key expires on its own; restricted app users may
        # legitimately lack DEL (limiter needs only INCR/EXPIRE/PING).
        ok = 0 < ttl <= 60
        print(f"[redis] ping/incr/expire/ttl {'PASS' if ok else 'FAIL'} ttl={ttl}")
        if not ok:
            failures += 1
    except Exception as exc:  # never leak URL/credentials in the error text
        print(f"[redis] FAIL ({type(exc).__name__})")
        failures += 1

    print(f"[summary] failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
