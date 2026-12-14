from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import RoutingStrategy, enum_type
from app.models.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.model import Model
    from app.models.provider import Provider
    from app.models.tenant import Tenant


class RoutingRule(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Per-tenant routing preference for a model/provider pair.

    Supports priority and fallback strategies; evaluation happens in the
    routing service (a later step).
    """

    __tablename__ = "routing_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "model_id", "provider_id"),
        CheckConstraint("priority >= 0", name="priority_non_negative"),
        Index(
            "ix_routing_rules_tenant_id_model_id_is_active",
            "tenant_id",
            "model_id",
            "is_active",
        ),
    )

    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete="RESTRICT"), nullable=False
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), nullable=False
    )
    routing_strategy: Mapped[RoutingStrategy] = mapped_column(
        enum_type(RoutingStrategy, "routing_strategy"),
        nullable=False,
        default=RoutingStrategy.PRIORITY,
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    tenant: Mapped[Tenant] = relationship(back_populates="routing_rules")
    model: Mapped[Model] = relationship(back_populates="routing_rules")
    provider: Mapped[Provider] = relationship()
