"""Schemas for operational visibility endpoints (super-admin only)."""

from pydantic import BaseModel, Field


class StaleReservationOut(BaseModel):
    request_id: str
    tenant_id: str
    provider_name: str | None
    model_name: str | None
    stream_status: str | None
    billing_status: str | None
    created_at: str | None
    age_minutes: float | None


class CircuitBreakerSummaryOut(BaseModel):
    state: str | None
    consecutive_failures: int | None


class OperationsOverviewOut(BaseModel):
    reconciliation_required_count: int
    oldest_reconciliation_at: str | None
    pending_reservations_count: int
    failed_transactions_count: int
    stale_reservations: list[StaleReservationOut]
    circuit_breakers: dict[str, CircuitBreakerSummaryOut]


class MarkStaleRequest(BaseModel):
    older_than_minutes: int = Field(default=30, ge=5, le=10080)
    limit: int = Field(default=100, ge=1, le=500)


class MarkStaleResponseOut(BaseModel):
    marked: int
    request_ids: list[str]


class AlertDispatchOut(BaseModel):
    name: str
    severity: str
    delivered: bool
    destination_configured: bool
    suppressed_cooldown: bool
    attempts: int = 0


class AlertEvaluationOut(BaseModel):
    alerts: list[AlertDispatchOut]
