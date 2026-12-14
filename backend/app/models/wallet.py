from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import WalletStatus, enum_type
from app.models.mixins import TimestampMixin, TenantScopedMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.transaction import Transaction


class Wallet(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Prepaid wallet, one per tenant.

    ``balance`` is the total credited amount and ``reserved_balance`` is the
    portion held for in-flight requests, so available funds are
    ``balance - reserved_balance``. Money is NUMERIC, never FLOAT, and the
    check constraints make negative or over-reserved balances impossible.

    Concurrency: billing code must lock the wallet row
    (``SELECT ... FOR UPDATE``) inside a single transaction before changing
    these values. The ledger table records every change.
    """

    __tablename__ = "wallets"
    __table_args__ = (
        UniqueConstraint("tenant_id"),
        CheckConstraint("balance >= 0", name="balance_non_negative"),
        CheckConstraint(
            "reserved_balance >= 0", name="reserved_balance_non_negative"
        ),
        CheckConstraint(
            "reserved_balance <= balance", name="reserved_within_balance"
        ),
        CheckConstraint("length(currency) = 3", name="currency_length"),
    )

    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0")
    )
    reserved_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0")
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[WalletStatus] = mapped_column(
        enum_type(WalletStatus, "wallet_status"),
        nullable=False,
        default=WalletStatus.ACTIVE,
    )

    tenant: Mapped[Tenant] = relationship(back_populates="wallet")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="wallet")
