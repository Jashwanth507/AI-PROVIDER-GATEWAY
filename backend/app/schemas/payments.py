"""Schemas for wallet top-up payments."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.catalogue import MoneyOut


class TopupCreateRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class TopupOrderOut(BaseModel):
    id: UUID
    provider: str
    provider_order_id: str
    receipt: str
    amount_minor: int
    amount: MoneyOut
    currency: str
    status: str
    created_at: datetime
    paid_at: datetime | None


class TopupCreateOut(TopupOrderOut):
    # Public Razorpay key id for hosted checkout; never the secret.
    key_id: str


class PaymentAdminOut(TopupOrderOut):
    tenant_id: UUID
    user_id: UUID | None
    provider_payment_id: str | None
    failure_reason: str | None


class WebhookAckOut(BaseModel):
    received: bool = True
    status: str
    credited: bool = False
