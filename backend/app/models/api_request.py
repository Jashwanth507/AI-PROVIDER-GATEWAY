from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin


class ApiRequest(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Metadata-only request log.

    Deliberately stores no API keys, credentials, prompts, or model output.
    ``model_name``/``provider_name`` are denormalized snapshots so the log stays
    readable if the catalogue changes. ``request_id`` is the gateway request id;
    ``upstream_request_id`` is the provider's own id for correlation.
    """

    __tablename__ = "api_requests"
    __table_args__ = (
        CheckConstraint(
            "status_code BETWEEN 100 AND 599", name="status_code_range"
        ),
        CheckConstraint("latency_ms >= 0", name="latency_non_negative"),
        Index("ix_api_requests_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_api_requests_request_id", "request_id"),
        Index("ix_api_requests_upstream_request_id", "upstream_request_id"),
    )

    api_key_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("api_keys.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    upstream_request_id: Mapped[str | None] = mapped_column(String(64))
    requested_model: Mapped[str | None] = mapped_column(String(128))
    served_model: Mapped[str | None] = mapped_column(String(128))
    model_name: Mapped[str | None] = mapped_column(String(128))
    provider_name: Mapped[str | None] = mapped_column(String(100))
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(64))
    routing_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Streaming lifecycle: started / completed / interrupted / failed.
    stream_status: Mapped[str | None] = mapped_column(String(32))
    usage_complete: Mapped[bool | None] = mapped_column(Boolean)
    # Wallet billing lifecycle and links to the ledger rows.
    billing_status: Mapped[str | None] = mapped_column(String(32))
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT")
    )
    settlement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT")
    )
    developer_charge: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    currency: Mapped[str | None] = mapped_column(String(3))
    pricing_version: Mapped[int | None] = mapped_column(Integer)

    tenant = relationship("Tenant")
    api_key = relationship("ApiKey")
    user = relationship("User")
