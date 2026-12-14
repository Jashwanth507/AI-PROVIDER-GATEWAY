from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.user import User


class ApiKey(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Hashed API key. The plaintext value is shown once at creation and never stored.

    ``key_prefix`` is public and used for lookup; because it is not unique, the
    authentication dependency must verify the secret hash against every key
    sharing a prefix.
    """

    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("length(key_hash) = 64", name="key_hash_sha256_length"),
        CheckConstraint("length(key_prefix) > 0", name="key_prefix_not_empty"),
        CheckConstraint(
            "revoked_at IS NULL OR is_active = false", name="revoked_keys_inactive"
        ),
        Index("ix_api_keys_tenant_id_is_active", "tenant_id", "is_active"),
        Index("ix_api_keys_tenant_id_user_id", "tenant_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Optional spend controls (wallet currency). NULL = no cap. Enforced
    # reservation-aware (settled + in-flight holds) at reservation time
    # under the wallet row lock.
    daily_spend_cap: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )
    monthly_spend_cap: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )
    # Optional IP/CIDR allowlist (max 50 entries enforced at API layer).
    # NULL/empty = unrestricted.
    allowed_ips: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)

    tenant: Mapped[Tenant] = relationship(back_populates="api_keys")
    user: Mapped[User | None] = relationship(back_populates="api_keys")
