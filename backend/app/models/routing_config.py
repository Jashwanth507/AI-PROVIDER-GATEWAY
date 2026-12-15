"""Platform-wide routing configuration (singleton row).

`provider_order` maps a requested model name to an ordered list of provider
ids; the routing engine honours it when `enabled` is true. See
app/services/routing_config.py.
"""

from __future__ import annotations

from sqlalchemy import Boolean, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class RoutingConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "routing_config"

    default_strategy: Mapped[str] = mapped_column(
        String(16), nullable=False, default="priority"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    provider_order: Mapped[dict[str, list[str]]] = mapped_column(
        JSON, nullable=False, default=dict
    )
