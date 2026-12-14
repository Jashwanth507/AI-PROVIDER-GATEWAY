"""Schemas for administrative wallet reconciliation."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalogue import MoneyOut


class ReconciliationUsageOut(BaseModel):
    id: UUID
    provider_name: str | None
    model_name: str | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    input_cost: MoneyOut | None
    output_cost: MoneyOut | None
    total_cost: MoneyOut | None
    currency: str | None
    pricing_version: int | None


class ReconciliationLedgerOut(BaseModel):
    id: UUID
    transaction_type: str
    amount: MoneyOut
    status: str
    description: str | None
    created_at: datetime


class ReconciliationAuditOut(BaseModel):
    gateway_request_id: str | None = None
    action: str | None = None
    admin_id: str | None = None
    admin_email: str | None = None
    reason: str | None = None
    evidence: str | None = None
    note: str | None = None
    previous_status: str | None = None
    resulting_status: str | None = None
    ledger_reference: str | None = None
    usage_record_id: str | None = None
    timestamp: str | None = None


class ReconciliationDetailOut(BaseModel):
    request_id: str
    tenant_id: UUID
    requested_model: str | None
    served_model: str | None
    provider_name: str | None
    status_code: int
    stream_status: str | None
    billing_status: str | None
    reservation_id: UUID | None
    reservation_amount: MoneyOut | None
    reservation_status: str | None
    reservation_outstanding: bool
    currency: str | None
    developer_charge: MoneyOut | None
    pricing_version: int | None
    usage: ReconciliationUsageOut | None
    settlement: ReconciliationLedgerOut | None
    release: ReconciliationLedgerOut | None
    calculated_charge: MoneyOut | None
    settlement_allowed: bool
    release_allowed: bool
    settlement_blocker: str | None
    release_blocker: str | None
    reconciliation_reason: str | None
    created_at: datetime
    last_reviewed_at: str | None
    audit_entries: list[ReconciliationAuditOut]


class ReconciliationActionOut(BaseModel):
    request_id: str
    action: str
    billing_status: str
    idempotent: bool
    ledger_reference: UUID | None
    message: str


def _clean_text(value: str) -> str:
    return value.strip()


class AdminReconciliationSettleRequest(BaseModel):
    """Settle using an existing trusted usage record; tokens are never typed in."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)
    expected_usage_record_id: UUID
    confirm: bool = Field(
        description="Must be true to confirm an explicit financial action.",
    )
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, value: str) -> str:
        cleaned = _clean_text(value)
        if len(cleaned) < 3:
            raise ValueError("reason must contain at least 3 non-space characters")
        return cleaned

    @field_validator("confirm")
    @classmethod
    def confirmation_required(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("explicit confirmation is required")
        return value


class AdminReconciliationReleaseRequest(BaseModel):
    """Release only with a mandatory reason and an evidence reference."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)
    evidence: str = Field(min_length=3, max_length=500)
    confirm: bool = Field(
        description="Must be true to confirm an explicit financial action.",
    )
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("reason", "evidence")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        cleaned = _clean_text(value)
        if len(cleaned) < 3:
            raise ValueError("value must contain at least 3 non-space characters")
        return cleaned

    @field_validator("confirm")
    @classmethod
    def confirmation_required(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("explicit confirmation is required")
        return value


class AdminReconciliationKeepPendingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, value: str) -> str:
        cleaned = _clean_text(value)
        if len(cleaned) < 3:
            raise ValueError("reason must contain at least 3 non-space characters")
        return cleaned


def serialize_usage(usage: Any) -> ReconciliationUsageOut | None:
    if usage is None:
        return None
    return ReconciliationUsageOut(
        id=usage.id,
        provider_name=usage.provider_name,
        model_name=usage.model_name,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        total_tokens=usage.total_tokens,
        input_cost=usage.input_cost,
        output_cost=usage.output_cost,
        total_cost=usage.total_cost,
        currency=usage.currency,
        pricing_version=usage.pricing_version,
    )


def serialize_ledger(entry: Any) -> ReconciliationLedgerOut | None:
    if entry is None:
        return None
    return ReconciliationLedgerOut(
        id=entry.id,
        transaction_type=entry.transaction_type.value,
        amount=entry.amount,
        status=entry.status.value,
        description=entry.description,
        created_at=entry.created_at,
    )
