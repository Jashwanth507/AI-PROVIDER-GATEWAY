from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ProviderStatus, enum_type
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.model import Model


class Provider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An upstream AI provider.

    ``provider_type`` identifies the adapter (e.g. ``top_billing``).
    ``is_mock`` distinguishes development mocks from real providers.
    ``last_synced_at`` records the last catalogue synchronization.

    This table holds no credentials. API keys and other secrets are supplied to
    adapters from environment variables or a secret manager, never from the
    database.
    """

    __tablename__ = "providers"
    __table_args__ = (
        CheckConstraint("priority >= 0", name="priority_non_negative"),
        CheckConstraint("timeout_seconds > 0", name="timeout_positive"),
        Index("ix_providers_status_priority", "status", "priority"),
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    provider_type: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )
    base_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProviderStatus] = mapped_column(
        enum_type(ProviderStatus, "provider_status"),
        nullable=False,
        default=ProviderStatus.ACTIVE,
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    timeout_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30
    )
    is_mock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    models: Mapped[list[Model]] = relationship(back_populates="provider")
