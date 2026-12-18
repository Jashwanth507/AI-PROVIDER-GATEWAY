"""Schemas for wallet, ledger and administrative billing endpoints."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.catalogue import MoneyOut


class WalletOut(BaseModel):
    id: UUID
    tenant_id: UUID
    balance: MoneyOut
    reserved_balance: MoneyOut
    available_balance: MoneyOut
    total_credited: MoneyOut
    total_debited: MoneyOut
    currency: str
    status: str
    updated_at: datetime
    # Admin listings only: the workspace (tenant) name, so an operator can
    # tell wallets apart without decoding tenant ids.
    tenant_name: str | None = None


class WalletTransactionOut(BaseModel):
    id: UUID
    transaction_type: str
    amount: MoneyOut
    balance_before: MoneyOut
    balance_after: MoneyOut
    status: str
    reference_id: str | None
    description: str | None
    created_at: datetime


class WalletTransactionList(BaseModel):
    data: list[WalletTransactionOut]
    limit: int
    offset: int


class AdminCreditRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=3, max_length=255)
    operation_id: str = Field(
        min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$"
    )


class AdminAdjustmentRequest(BaseModel):
    amount: Decimal
    reason: str = Field(min_length=3, max_length=255)
    operation_id: str = Field(
        min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$"
    )

    @field_validator("amount")
    @classmethod
    def non_zero(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("adjustment amount must be non-zero")
        return value


class AdminPriceCreateRequest(BaseModel):
    model_id: UUID
    input_price_per_million: Decimal = Field(ge=0)
    output_price_per_million: Decimal = Field(ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    effective_from: datetime | None = None
    provider_input_cost_per_million: Decimal | None = Field(default=None, ge=0)
    provider_output_cost_per_million: Decimal | None = Field(default=None, ge=0)


class AdminPriceOut(BaseModel):
    id: UUID
    model_id: UUID
    currency: str
    input_price_per_million: MoneyOut
    output_price_per_million: MoneyOut
    version: int
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool


class ReconciliationItemOut(BaseModel):
    request_id: str
    tenant_id: UUID
    billing_status: str | None
    requested_model: str | None
    served_model: str | None
    reservation_id: UUID | None
    developer_charge: MoneyOut | None
    created_at: datetime
