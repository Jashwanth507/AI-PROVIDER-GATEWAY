from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.model import Model


class ModelPrice(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Versioned developer-facing price for one model.

    Prices are per million tokens in ``currency``. Provider cost columns are
    kept separate from the developer price; NULL means unknown, never zero.
    """

    __tablename__ = "model_prices"
    __table_args__ = (
        UniqueConstraint("model_id", "version"),
        CheckConstraint(
            "input_price_per_million >= 0", name="input_price_non_negative"
        ),
        CheckConstraint(
            "output_price_per_million >= 0", name="output_price_non_negative"
        ),
        CheckConstraint(
            "provider_input_cost_per_million IS NULL "
            "OR provider_input_cost_per_million >= 0",
            name="provider_input_cost_non_negative",
        ),
        CheckConstraint(
            "provider_output_cost_per_million IS NULL "
            "OR provider_output_cost_per_million >= 0",
            name="provider_output_cost_non_negative",
        ),
        CheckConstraint("version > 0", name="version_positive"),
        Index("ix_model_prices_model_id_active", "model_id", "is_active"),
    )

    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete="RESTRICT"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    input_price_per_million: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False
    )
    output_price_per_million: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False
    )
    provider_input_cost_per_million: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6)
    )
    provider_output_cost_per_million: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6)
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    model: Mapped[Model] = relationship()
