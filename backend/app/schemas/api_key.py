"""Request/response schemas for API key management."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.scopes import validate_scopes
from app.schemas.catalogue import MoneyOut

DEFAULT_SCOPES = ("models:read",)


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPES))
    expires_at: datetime | None = None
    daily_spend_cap: Decimal | None = Field(default=None, ge=0)
    monthly_spend_cap: Decimal | None = Field(default=None, ge=0)
    allowed_ips: list[str] | None = Field(default=None, max_length=50)

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        import ipaddress

        cleaned = [entry.strip() for entry in value if entry.strip()]
        if len(cleaned) > 50:
            raise ValueError("allowed_ips supports at most 50 entries")
        for entry in cleaned:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"invalid IP or CIDR range: {entry}") from exc
        return cleaned or None

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("scopes")
    @classmethod
    def validate_scope_list(cls, value: list[str]) -> list[str]:
        return validate_scopes(value)

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if value <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return value


class ApiKeyResponse(BaseModel):
    """Key metadata. Never contains the secret or its hash."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    key_prefix: str
    scopes: list[str]
    daily_spend_cap: MoneyOut | None = None
    monthly_spend_cap: MoneyOut | None = None
    allowed_ips: list[str] | None = None
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    is_active: bool
    user_id: UUID | None


class ApiKeyCreatedResponse(ApiKeyResponse):
    api_key: str = Field(
        description="Full API key. Shown only once and cannot be retrieved again."
    )
