"""Razorpay adapter (REST API, no SDK dependency).

Docs: https://razorpay.com/docs/api/orders/ and
https://razorpay.com/docs/webhooks/validate-test/
- Create order: POST /v1/orders, HTTP Basic auth (key_id:key_secret),
  amount in smallest currency unit (paise for INR), unique `receipt`
  acts as the provider-side idempotency key.
- Webhooks: `X-Razorpay-Signature` = hex HMAC-SHA256(raw body,
  webhook_secret); `x-razorpay-event-id` is unique per event (dedup key).
  Razorpay retries non-2xx deliveries for 24h with exponential backoff.

Credentials are read from settings only and never logged. Errors are
translated to sanitized PaymentAdapterError values (status/type only).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

import httpx

from app.core.config import settings
from app.payments.base import (
    CreatedOrder,
    FetchedPayment,
    PaymentAdapterError,
    PaymentNotConfiguredError,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://api.razorpay.com/v1"


class RazorpayAdapter:
    provider_name = "razorpay"

    def __init__(
        self,
        *,
        key_id: str | None = None,
        key_secret: str | None = None,
        webhook_secret: str | None = None,
        base_url: str = BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._key_id = key_id if key_id is not None else settings.razorpay_key_id
        self._key_secret = (
            key_secret
            if key_secret is not None
            else settings.razorpay_key_secret.get_secret_value()
        )
        self._webhook_secret = (
            webhook_secret
            if webhook_secret is not None
            else settings.razorpay_webhook_secret.get_secret_value()
        )
        self._base_url = base_url.rstrip("/")
        self._transport = transport
        self._timeout = timeout_seconds

    @property
    def key_id(self) -> str:
        """Public key id (safe to expose to checkout JS; never the secret)."""
        return self._key_id

    def is_configured(self) -> bool:
        return bool(self._key_id and self._key_secret and self._webhook_secret)

    def _require_configured(self) -> None:
        if not self.is_configured():
            raise PaymentNotConfiguredError(
                "Razorpay credentials are not configured"
            )

    async def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            auth=(self._key_id, self._key_secret),
            timeout=self._timeout,
            transport=self._transport,
        )

    async def create_order(
        self, *, amount_minor: int, currency: str, receipt: str, notes: dict
    ) -> CreatedOrder:
        self._require_configured()
        payload = {
            "amount": int(amount_minor),
            "currency": currency,
            "receipt": receipt,
            "notes": notes,
        }
        started = time.monotonic()
        try:
            async with await self._client() as client:
                response = await client.post("/orders", json=payload)
        except httpx.TimeoutException as exc:
            raise PaymentAdapterError("Payment provider timed out") from exc
        except httpx.HTTPError as exc:
            raise PaymentAdapterError("Could not reach payment provider") from exc
        if response.status_code >= 400:
            logger.warning(
                "Razorpay order creation failed HTTP %s (%.0fms)",
                response.status_code,
                (time.monotonic() - started) * 1000,
            )
            raise PaymentAdapterError(
                f"Payment provider rejected order creation (HTTP {response.status_code})"
            )
        try:
            data = response.json()
            return CreatedOrder(
                provider_order_id=str(data["id"]),
                amount_minor=int(data["amount"]),
                currency=str(data["currency"]),
                status=str(data.get("status") or "created"),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise PaymentAdapterError(
                "Payment provider returned an invalid order response"
            ) from exc

    async def fetch_payment(self, payment_id: str) -> FetchedPayment:
        self._require_configured()
        try:
            async with await self._client() as client:
                response = await client.get(f"/payments/{payment_id}")
        except httpx.TimeoutException as exc:
            raise PaymentAdapterError("Payment provider timed out") from exc
        except httpx.HTTPError as exc:
            raise PaymentAdapterError("Could not reach payment provider") from exc
        if response.status_code >= 400:
            raise PaymentAdapterError(
                f"Payment lookup failed (HTTP {response.status_code})"
            )
        try:
            data = response.json()
            return FetchedPayment(
                provider_payment_id=str(data["id"]),
                provider_order_id=str(data["order_id"]) if data.get("order_id") else None,
                amount_minor=int(data["amount"]),
                currency=str(data["currency"]),
                status=str(data.get("status") or ""),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise PaymentAdapterError(
                "Payment provider returned an invalid payment response"
            ) from exc

    def verify_webhook_signature(self, raw_body: bytes, signature: str | None) -> bool:
        if not self._webhook_secret or not signature:
            return False
        expected = hmac.new(
            self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature.strip().lower())
