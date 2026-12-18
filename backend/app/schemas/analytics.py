"""Schemas for usage analytics: super-admin views and the developer summary."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.schemas.catalogue import MoneyOut


class CurrencyAmountOut(BaseModel):
    currency: str
    total: MoneyOut


class AnalyticsOverviewOut(BaseModel):
    total_requests: int
    successful_requests: int
    failed_requests: int
    interrupted_requests: int
    streaming_requests: int
    non_streaming_requests: int
    success_rate: float | None
    failure_rate: float | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    average_latency_ms: float | None
    developer_charges_by_currency: list[CurrencyAmountOut]
    provider_costs_by_currency: list[CurrencyAmountOut]
    margin_by_currency: list[CurrencyAmountOut]
    requests_without_usage: int
    usage_without_developer_cost: int
    provider_cost_unknown_count: int


class UsageBreakdownRowOut(BaseModel):
    provider_name: str | None
    model_name: str | None
    currency: str | None
    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    developer_charges: MoneyOut | None
    provider_costs: MoneyOut | None
    provider_cost_unknown_count: int


class ProviderAnalyticsRowOut(BaseModel):
    provider_name: str | None
    requests: int
    successful_requests: int
    failed_requests: int
    interrupted_requests: int
    success_rate: float | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    average_latency_ms: float | None
    developer_charges_by_currency: list[CurrencyAmountOut]
    provider_costs_by_currency: list[CurrencyAmountOut]


class ModelAnalyticsRowOut(BaseModel):
    model_name: str | None
    requests: int
    successful_requests: int
    failed_requests: int
    interrupted_requests: int
    success_rate: float | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    average_latency_ms: float | None
    developer_charges_by_currency: list[CurrencyAmountOut]
    provider_costs_by_currency: list[CurrencyAmountOut]


class LatencyGroupOut(BaseModel):
    count: int
    average_ms: float | None


class ProviderLatencyOut(LatencyGroupOut):
    provider_name: str | None


class ModelLatencyOut(LatencyGroupOut):
    model_name: str | None


class LatencyOut(BaseModel):
    count: int
    average_ms: float | None
    median_ms: float | None
    p95_ms: float | None
    by_provider: list[ProviderLatencyOut]
    by_model: list[ModelLatencyOut]


class ErrorTypeCountOut(BaseModel):
    error_type: str
    count: int


class StatusCodeCountOut(BaseModel):
    status_code: int
    count: int


class ErrorsOut(BaseModel):
    total_requests: int
    timeout_count: int
    timeout_rate: float | None
    by_error_type: list[ErrorTypeCountOut]
    by_status_code: list[StatusCodeCountOut]


# --- Tenant (developer) usage summary: no provider costs or margin ---------



class TenantModelUsageOut(BaseModel):
    model_name: str | None
    requests: int
    failed_requests: int
    success_rate: float | None
    total_tokens: int
    average_latency_ms: float | None
    charges_by_currency: list[CurrencyAmountOut]


class TenantDailyUsageOut(BaseModel):
    date: str
    requests: int
    failed_requests: int
    total_tokens: int
    charges_by_currency: list[CurrencyAmountOut]


class TenantRecentRequestOut(BaseModel):
    request_id: str
    created_at: datetime
    model_name: str | None
    provider_name: str | None
    status_code: int
    stream_status: str | None
    latency_ms: int
    error_type: str | None
    developer_charge: MoneyOut | None
    currency: str | None


class TenantUsageSummaryOut(BaseModel):
    start: datetime
    end: datetime
    total_requests: int
    successful_requests: int
    failed_requests: int
    success_rate: float | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    average_latency_ms: float | None
    charges_by_currency: list[CurrencyAmountOut]
    models: list[TenantModelUsageOut]
    daily: list[TenantDailyUsageOut]
    errors_by_type: list[ErrorTypeCountOut]
    recent_requests: list[TenantRecentRequestOut]
