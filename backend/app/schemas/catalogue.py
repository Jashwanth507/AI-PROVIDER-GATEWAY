"""Schemas for the model catalogue (public and administrative)."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, PlainSerializer

# Serialize money as an exact decimal string, not a float.
MoneyOut = Annotated[
    Decimal,
    PlainSerializer(
        lambda value: format(value.normalize(), "f"),
        return_type=str,
        when_used="json",
    ),
]


class ProviderOut(BaseModel):
    id: UUID
    name: str
    provider_type: str
    status: str
    is_mock: bool
    priority: int
    last_synced_at: datetime | None


class ModelOut(BaseModel):
    id: UUID
    provider_id: UUID
    provider_name: str
    provider_type: str
    provider_is_mock: bool
    model_name: str
    public_model_id: str | None
    display_name: str
    description: str | None = None
    capabilities: list[str] | None
    input_modalities: list[str] | None
    output_modalities: list[str] | None
    context_window: int | None
    max_output_tokens: int | None
    input_price: MoneyOut | None
    output_price: MoneyOut | None
    supports_streaming: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ModelListResponse(BaseModel):
    object: str = "list"
    data: list[ModelOut]


class AdminModelCreate(BaseModel):
    provider_id: UUID
    model_name: str = Field(min_length=1, max_length=128)
    public_model_id: str | None = Field(default=None, max_length=128)
    display_name: str = Field(min_length=1, max_length=128)
    capabilities: list[str] = Field(default_factory=list)
    input_modalities: list[str] | None = None
    output_modalities: list[str] | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    input_price: Decimal | None = Field(default=None, ge=0)
    output_price: Decimal | None = Field(default=None, ge=0)
    supports_streaming: bool = False
    is_active: bool = True


class AdminModelUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    public_model_id: str | None = Field(default=None, max_length=128)
    capabilities: list[str] | None = None
    input_modalities: list[str] | None = None
    output_modalities: list[str] | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    input_price: Decimal | None = Field(default=None, ge=0)
    output_price: Decimal | None = Field(default=None, ge=0)
    supports_streaming: bool | None = None
    is_active: bool | None = None


class SyncReportOut(BaseModel):
    provider: str
    status: str
    models_seen: int = 0
    created: int = 0
    updated: int = 0
    message: str | None = None
    synced_at: datetime | None = None


class SyncResponseOut(BaseModel):
    results: list[SyncReportOut]
