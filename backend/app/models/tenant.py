from __future__ import annotations

from typing import TYPE_CHECKING

from decimal import Decimal

from sqlalchemy import Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import TenantStatus, enum_type
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.api_key import ApiKey
    from app.models.routing_rule import RoutingRule
    from app.models.user import User
    from app.models.wallet import Wallet


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An isolated customer account. Every tenant-owned row carries its id."""

    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    status: Mapped[TenantStatus] = mapped_column(
        enum_type(TenantStatus, "tenant_status"),
        nullable=False,
        default=TenantStatus.ACTIVE,
    )
    # Optional monthly project (tenant) spend cap in wallet currency.
    # NULL = no cap. Enforced reservation-aware at reservation time.
    monthly_spend_cap: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )

    users: Mapped[list[User]] = relationship(back_populates="tenant")
    api_keys: Mapped[list[ApiKey]] = relationship(back_populates="tenant")
    wallet: Mapped[Wallet | None] = relationship(
        back_populates="tenant", uselist=False
    )
    routing_rules: Mapped[list[RoutingRule]] = relationship(back_populates="tenant")
