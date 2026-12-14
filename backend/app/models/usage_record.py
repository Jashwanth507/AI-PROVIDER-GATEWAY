from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import (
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


class UsageRecord(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Measured token usage and cost for one upstream call.

    Token counts come from the provider response (or its usage object); they
    are never fabricated. ``total_tokens`` is constrained to equal
    ``input_tokens + output_tokens``.

    ``provider_id``/``model_id`` are nullable because the local model catalogue
    may not contain the served model yet; ``provider_name``/``model_name`` then
    preserve the real upstream identifiers. Costs are nullable: NULL means the
    request has not been priced or settled by a wallet implementation, which is
    different from a zero charge.
    """

    __tablename__ = "usage_records"
    __table_args__ = (
        CheckConstraint("input_tokens >= 0", name="input_tokens_non_negative"),
        CheckConstraint("output_tokens >= 0", name="output_tokens_non_negative"),
        CheckConstraint(
            "total_tokens = input_tokens + output_tokens", name="total_tokens_match"
        ),
        CheckConstraint("input_cost >= 0", name="input_cost_non_negative"),
        CheckConstraint("output_cost >= 0", name="output_cost_non_negative"),
        CheckConstraint("total_cost >= 0", name="total_cost_non_negative"),
        Index("ix_usage_records_tenant_id_created_at", "tenant_id", "created_at"),
        # At most one usage row per gateway request (idempotency backstop).
        Index("uq_usage_records_request_id", "request_id", unique=True),
        Index("ix_usage_records_upstream_request_id", "upstream_request_id"),
        Index("ix_usage_records_api_key_id_created_at", "api_key_id", "created_at"),
    )

    api_key_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("api_keys.id", ondelete="RESTRICT"), nullable=False
    )
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), nullable=True
    )
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="RESTRICT"), nullable=True
    )
    provider_name: Mapped[str | None] = mapped_column(String(100))
    model_name: Mapped[str | None] = mapped_column(String(128))
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    upstream_request_id: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    output_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    total_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    currency: Mapped[str | None] = mapped_column(String(3))
    pricing_version: Mapped[int | None] = mapped_column(Integer)
    provider_input_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    provider_output_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    provider_total_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))

    tenant = relationship("Tenant")
    api_key = relationship("ApiKey")
    provider = relationship("Provider")
    model = relationship("Model")
