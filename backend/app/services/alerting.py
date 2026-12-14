"""Configurable operational alerting (interface + evaluation).

Delivery is honest by construction: with no webhook URL configured,
alerts are logged and reported as ``delivered=False`` — never claimed as
sent. With `ALERT_WEBHOOK_URL` set, a sanitized JSON payload (severity,
name, message, numeric context, timestamp — no secrets, no tenant ids, no
financial amounts) is POSTed with a 5s timeout. Per-alert cooldown
prevents storms; failed deliveries also start the cooldown.

Evaluation is on-demand (no scheduler exists in this codebase): call the
super-admin evaluate endpoint or invoke `evaluate_alerts` from an
operator's cron. Nothing here retries paid operations or mutates
financial state.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import ApiRequest, Transaction, TransactionStatus, Wallet
from app.models.enums import WalletStatus
from app.routing.dependencies import get_circuit_breaker_registry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Alert:
    name: str
    severity: str  # info | warning | critical
    message: str
    context: dict = field(default_factory=dict)


class AlertDispatcher:
    """Deduplicating dispatcher with configurable webhook delivery."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_sent: dict[str, float] = {}
        # Injectable httpx transport for tests (None in production).
        self.transport = None

    def clear(self) -> None:
        with self._lock:
            self._last_sent.clear()

    def dispatch(self, alert: Alert, *, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        cooldown = max(0, int(settings.alert_cooldown_seconds))
        with self._lock:
            last = self._last_sent.get(alert.name)
            if last is not None and now - last < cooldown:
                return {
                    "name": alert.name,
                    "severity": alert.severity,
                    "delivered": False,
                    "destination_configured": bool(settings.alert_webhook_url),
                    "suppressed_cooldown": True,
                    "attempts": 0,
                }
            self._last_sent[alert.name] = now

        configured = bool(settings.alert_webhook_url)
        if not configured:
            logger.warning(
                "Alert not delivered (no webhook configured): %s [%s] %s",
                alert.name,
                alert.severity,
                alert.message,
            )
            return {
                "name": alert.name,
                "severity": alert.severity,
                "delivered": False,
                "destination_configured": False,
                "suppressed_cooldown": False,
                "attempts": 0,
            }

        payload = _shape_payload(
            alert,
            {
                "alert": alert.name,
                "severity": alert.severity,
                "message": alert.message,
                "context": {k: v for k, v in alert.context.items()},
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "service": settings.app_name,
                "environment": settings.app_env,
            },
        )
        delivered = False
        attempts = 0
        max_attempts = max(1, min(3, int(settings.alert_delivery_attempts)))
        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                with httpx.Client(
                    timeout=5.0, transport=self.transport
                ) as client:
                    response = client.post(
                        settings.alert_webhook_url, json=payload
                    )
                    delivered = 200 <= response.status_code < 300
                    if delivered:
                        break
                    logger.warning(
                        "Alert webhook returned HTTP %s for %s (attempt %d/%d)",
                        response.status_code,
                        alert.name,
                        attempt,
                        max_attempts,
                    )
            except httpx.HTTPError:
                logger.warning(
                    "Alert webhook delivery failed for %s (attempt %d/%d)",
                    alert.name,
                    attempt,
                    max_attempts,
                )
            if attempt < max_attempts:
                time.sleep(0.2 * attempt)
        return {
            "name": alert.name,
            "severity": alert.severity,
            "delivered": delivered,
            "destination_configured": True,
            "suppressed_cooldown": False,
            "attempts": attempts,
        }


def _shape_payload(alert: Alert, generic: dict) -> dict:
    """Shape the payload for common chat webhook receivers.

    Slack and MS Teams incoming webhooks read a `text` field; Discord
    reads `content`/`embeds`. Unknown destinations receive the generic
    payload unchanged. No secrets are added in any shape.
    """
    from urllib.parse import urlparse

    host = (urlparse(settings.alert_webhook_url).hostname or "").lower()
    heading = f"[{alert.severity}] {alert.message}"
    if "slack.com" in host or "office.com" in host or "office365.com" in host:
        return {"text": heading}
    if "discord.com" in host or "discordapp.com" in host:
        return {
            "content": heading,
            "embeds": [
                {
                    "title": alert.name,
                    "description": alert.message,
                    "fields": [
                        {"name": str(k), "value": str(v), "inline": True}
                        for k, v in list(alert.context.items())[:10]
                    ],
                }
            ],
        }
    return generic


dispatcher = AlertDispatcher()


def evaluate_alerts(session: Session) -> list[Alert]:
    """Evaluate operational conditions; returns alerts to dispatch."""
    alerts: list[Alert] = []

    try:
        recon_count = int(
            session.execute(
                select(func.count()).select_from(ApiRequest).where(
                    ApiRequest.billing_status == "reconciliation_required"
                )
            ).scalar()
            or 0
        )
    except SQLAlchemyError:
        logger.warning("Alert evaluation DB query failed", exc_info=True)
        return [
            Alert(
                "database_unavailable",
                "critical",
                "Database query failed during alert evaluation",
                {},
            )
        ]

    threshold = max(1, int(settings.alert_reconciliation_backlog_threshold))
    if recon_count >= threshold:
        alerts.append(
            Alert(
                "reconciliation_backlog",
                "critical" if recon_count >= threshold * 2 else "warning",
                f"{recon_count} requests require billing reconciliation (threshold {threshold})",
                {"count": recon_count, "threshold": threshold},
            )
        )

    cutoff = datetime.now(timezone.utc) - timedelta(
        minutes=max(1, int(settings.alert_stale_reservation_minutes))
    )
    stale_count = int(
        session.execute(
            select(func.count()).select_from(ApiRequest).where(
                ApiRequest.billing_status == "reserved",
                ApiRequest.created_at < cutoff,
            )
        ).scalar()
        or 0
    )
    if stale_count > 0:
        alerts.append(
            Alert(
                "stale_reservations",
                "warning",
                f"{stale_count} reserved requests older than {settings.alert_stale_reservation_minutes} minutes have no finalization",
                {"count": stale_count},
            )
        )

    failed_tx = int(
        session.execute(
            select(func.count()).select_from(Transaction).where(
                Transaction.status == TransactionStatus.FAILED
            )
        ).scalar()
        or 0
    )
    if failed_tx > 0:
        alerts.append(
            Alert(
                "failed_wallet_transactions",
                "warning",
                f"{failed_tx} wallet transactions are in failed status",
                {"count": failed_tx},
            )
        )

    low_balance_count = int(
        session.execute(
            select(func.count()).select_from(Wallet).where(
                Wallet.status == WalletStatus.ACTIVE,
                (Wallet.balance - Wallet.reserved_balance)
                < settings.wallet_low_balance_threshold,
            )
        ).scalar()
        or 0
    )
    if low_balance_count > 0:
        alerts.append(
            Alert(
                "wallet_low_balance",
                "warning",
                f"{low_balance_count} active wallet(s) are below the low-balance threshold",
                {"count": low_balance_count},
            )
        )

    for provider, state in sorted(
        get_circuit_breaker_registry().snapshot().items()
    ):
        if state.get("state") == "open":
            alerts.append(
                Alert(
                    "circuit_open",
                    "warning",
                    f"Circuit breaker is open for provider {provider}",
                    {"provider": provider},
                )
            )
    return alerts


def dispatch_evaluated(session: Session) -> list[dict]:
    """Evaluate and dispatch all triggered alerts (cooldown applies)."""
    return [dispatcher.dispatch(alert) for alert in evaluate_alerts(session)]


def dispatch_test_alert() -> dict:
    """Safe manual test: never touches customers or financial state."""
    return dispatcher.dispatch(
        Alert(
            "test_alert",
            "info",
            "Manual test alert from the operations test endpoint",
            {"source": "admin_test_endpoint"},
        )
    )
