"""Schemas for the super-admin management APIs."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class AdminUserOut(BaseModel):
    id: UUID
    email: str
    full_name: str | None
    role: str
    status: str
    tenant_id: UUID
    tenant_name: str
    created_at: datetime


class AdminTenantOut(BaseModel):
    id: UUID
    name: str
    slug: str
    status: str
    created_at: datetime


class AdminTenantKeyOut(BaseModel):
    id: UUID
    name: str
    key_prefix: str
    is_active: bool
    expires_at: datetime | None
    last_used_at: datetime | None


class CurrencyTotalOut(BaseModel):
    currency: str
    total: Decimal


class AdminTenantUsageOut(BaseModel):
    total_requests: int
    total_tokens: int
    developer_charges_by_currency: list[CurrencyTotalOut]


class AdminWalletSummaryOut(BaseModel):
    id: UUID
    balance: Decimal
    reserved_balance: Decimal
    available_balance: Decimal
    currency: str
    status: str


class AdminTenantDetailOut(AdminTenantOut):
    wallet: AdminWalletSummaryOut | None
    api_keys: list[AdminTenantKeyOut]
    usage: AdminTenantUsageOut


class AdminTenantUpdateRequest(BaseModel):
    status: Literal["active", "suspended"]


class AdminProviderUpdateRequest(BaseModel):
    status: Literal["active", "disabled"]


class RoutingProviderOut(BaseModel):
    provider_id: UUID
    provider_name: str
    provider_type: str
    provider_status: str
    model_id: UUID
    model_active: bool
    priority: int
    preview_eligible: bool


class RoutingModelOut(BaseModel):
    model_name: str
    providers: list[RoutingProviderOut]
    provider_order: list[UUID]
    preview_provider_id: UUID | None


class RoutingConfigOut(BaseModel):
    default_strategy: str
    enabled: bool
    updated_at: datetime
    models: list[RoutingModelOut]


class RoutingUpdateRequest(BaseModel):
    default_strategy: Literal["priority", "cheapest", "fallback"]
    enabled: bool
    provider_order: dict[str, list[UUID]] = Field(default_factory=dict)


class AuditLogOut(BaseModel):
    id: UUID
    actor_user_id: UUID | None
    actor_email: str | None
    action: str
    target_type: str
    target_id: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class AdminWebhookOut(BaseModel):
    id: UUID
    tenant_id: UUID
    tenant_name: str
    url: str
    events: list[str]
    enabled: bool
    created_at: datetime
    delivery_count: int


class AdminWebhookDeliveryOut(BaseModel):
    id: UUID
    endpoint_id: UUID
    tenant_id: UUID
    tenant_name: str
    event_type: str
    status: str
    attempts: int
    last_error: str | None
    delivered_at: datetime | None
    created_at: datetime


class ProviderBalanceOut(BaseModel):
    provider: str
    currency: str
    balance: Decimal | None
    reserved: Decimal | None
    estimated: bool
    starting_credit: Decimal | None
    provider_cost: Decimal
    user_revenue: Decimal
    margin: Decimal
    low_balance_threshold: Decimal
    low_balance: bool
    fetched_at: datetime
