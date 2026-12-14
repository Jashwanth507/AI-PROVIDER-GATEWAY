"""Tenant outgoing webhooks: signed delivery with bounded retries.

Endpoints subscribe per tenant (JWT-managed CRUD in routes/webhooks.py;
secret shown once at creation, stored server-side, never returned by
reads). Deliveries are recorded append-only. Delivery failures never
propagate into financial operations: `deliver_event` swallows transport
errors after recording them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import TenantWebhook, WebhookDelivery

logger = logging.getLogger(__name__)

# Injectable for tests (httpx transport); None in production.
transport: httpx.BaseTransport | None = None

_MAX_ATTEMPTS = 2
_TIMEOUT_SECONDS = 3.0


def sign_payload(secret: str, event_id: str, timestamp: str, body: bytes) -> str:
    signed = f"{event_id}.{timestamp}.".encode() + body
    signature = hmac.new(
        secret.encode("utf-8"), signed, hashlib.sha256
    ).hexdigest()
    return f"sha256={signature}"


def deliver_event(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    event_type: str,
    data: dict,
    dedup_key: str | None = None,
) -> int:
    """Deliver one event to all subscribed endpoints. Returns attempts made.

    Never raises: transport/DB failures are recorded/logged (type/status
    only) and swallowed so callers' financial flows are unaffected.
    """
    try:
        endpoints = list(
            session.scalars(
                select(TenantWebhook).where(
                    TenantWebhook.tenant_id == tenant_id,
                    TenantWebhook.enabled.is_(True),
                )
            ).all()
        )
    except SQLAlchemyError:
        logger.warning("Webhook endpoint lookup failed", exc_info=True)
        session.rollback()
        return 0

    subscribed = [
        ep
        for ep in endpoints
        if event_type in (ep.events or []) or "*" in (ep.events or [])
    ]
    if not subscribed:
        return 0

    attempts_made = 0
    for endpoint in subscribed:
        if dedup_key is not None:
            existing = session.scalar(
                select(WebhookDelivery.id).where(
                    WebhookDelivery.endpoint_id == endpoint.id,
                    WebhookDelivery.dedup_key == dedup_key,
                )
            )
            if existing is not None:
                continue

        event_id = f"wh_{uuid.uuid4().hex}"
        timestamp = str(int(time.time()))
        payload = {
            "id": event_id,
            "type": event_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        body = json.dumps(payload, separators=(",", ":")).encode()
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Id": event_id,
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": sign_payload(
                endpoint.secret, event_id, timestamp, body
            ),
        }

        delivered = False
        last_error: str | None = None
        attempts = 0
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            attempts = attempt
            attempts_made += 1
            try:
                with httpx.Client(
                    timeout=_TIMEOUT_SECONDS, transport=transport
                ) as client:
                    response = client.post(endpoint.url, content=body, headers=headers)
                if 200 <= response.status_code < 300:
                    delivered = True
                    break
                last_error = f"http_{response.status_code}"
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
            if attempt < _MAX_ATTEMPTS:
                time.sleep(0.2 * attempt)

        try:
            session.add(
                WebhookDelivery(
                    tenant_id=tenant_id,
                    endpoint_id=endpoint.id,
                    event_type=event_type,
                    dedup_key=dedup_key,
                    payload=payload,
                    status="delivered" if delivered else "failed",
                    attempts=attempts,
                    last_error=None if delivered else last_error,
                    delivered_at=datetime.now(timezone.utc) if delivered else None,
                )
            )
            session.commit()
        except SQLAlchemyError:
            session.rollback()
            logger.warning("Webhook delivery record failed", exc_info=True)

    return attempts_made
