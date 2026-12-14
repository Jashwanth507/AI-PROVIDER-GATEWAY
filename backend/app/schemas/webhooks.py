"""Schemas for tenant outgoing webhooks."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class TenantWebhookCreateRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2048)
    events: list[str] = Field(min_length=1, max_length=20)


class TenantWebhookOut(BaseModel):
    id: UUID
    url: str
    events: list[str]
    enabled: bool
    created_at: datetime


class TenantWebhookCreatedOut(TenantWebhookOut):
    # Shown exactly once at creation; never returned by read endpoints.
    secret: str
