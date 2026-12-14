"""Provider-agnostic payment adapter interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class PaymentAdapterError(Exception):
    """Sanitized provider failure (never carries credentials or bodies)."""


class PaymentNotConfiguredError(PaymentAdapterError):
    """Credentials for this provider are not configured."""


@dataclass(frozen=True)
class CreatedOrder:
    provider_order_id: str
    amount_minor: int
    currency: str
    status: str


@dataclass(frozen=True)
class FetchedPayment:
    provider_payment_id: str
    provider_order_id: str | None
    amount_minor: int
    currency: str
    status: str


class PaymentAdapter(Protocol):
    """Minimal hosted-checkout adapter surface used by the wallet service."""

    provider_name: str

    def is_configured(self) -> bool:
        ...

    async def create_order(
        self, *, amount_minor: int, currency: str, receipt: str, notes: dict
    ) -> CreatedOrder:
        ...

    async def fetch_payment(self, payment_id: str) -> FetchedPayment:
        ...

    def verify_webhook_signature(self, raw_body: bytes, signature: str | None) -> bool:
        ...
