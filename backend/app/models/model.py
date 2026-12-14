from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.provider import Provider
    from app.models.routing_rule import RoutingRule


class Model(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A model offered by a provider.

    Pricing and context window are nullable: the catalogue never invents
    metadata a provider did not report. NULL pricing means "unknown", not free,
    and such a model must not be billed until a rate is configured.
    """

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("provider_id", "model_name"),
        CheckConstraint("input_price >= 0", name="input_price_non_negative"),
        CheckConstraint("output_price >= 0", name="output_price_non_negative"),
        CheckConstraint("context_window > 0", name="context_window_positive"),
        CheckConstraint(
            "max_output_tokens IS NULL OR max_output_tokens > 0",
            name="max_output_tokens_positive",
        ),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    public_model_id: Mapped[str | None] = mapped_column(
        String(128), index=True
    )
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    capabilities: Mapped[list[str] | None] = mapped_column(JSON)
    input_modalities: Mapped[list[str] | None] = mapped_column(JSON)
    output_modalities: Mapped[list[str] | None] = mapped_column(JSON)
    provider_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    input_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    output_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    context_window: Mapped[int | None] = mapped_column(Integer)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer)
    supports_streaming: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    provider: Mapped[Provider] = relationship(back_populates="models")
    routing_rules: Mapped[list[RoutingRule]] = relationship(back_populates="model")
