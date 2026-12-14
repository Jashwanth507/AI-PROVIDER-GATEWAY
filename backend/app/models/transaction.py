from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import TransactionStatus, TransactionType, enum_type
from app.models.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.tenant import Tenant
    from app.models.wallet import Wallet


class Transaction(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Immutable ledger entry for every wallet movement.

    ``amount`` is always positive; ``transaction_type`` gives it meaning
    (credit, debit, reservation, settlement, refund, release). The unique
    ``(tenant_id, idempotency_key)`` constraint is what prevents a retried
    request from being charged twice. ``balance_before``/``balance_after``
    make the history auditable and reconcilable against the wallet.
    """

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(
            "balance_before >= 0", name="balance_before_non_negative"
        ),
        CheckConstraint("balance_after >= 0", name="balance_after_non_negative"),
        Index("ix_transactions_wallet_id_created_at", "wallet_id", "created_at"),
        Index("ix_transactions_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_transactions_reference_id", "reference_id"),
    )

    wallet_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False
    )
    transaction_type: Mapped[TransactionType] = mapped_column(
        enum_type(TransactionType, "transaction_type"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    balance_before: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    status: Mapped[TransactionStatus] = mapped_column(
        enum_type(TransactionStatus, "transaction_status"),
        nullable=False,
        default=TransactionStatus.PENDING,
    )
    reference_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    wallet: Mapped[Wallet] = relationship(back_populates="transactions")
    tenant: Mapped[Tenant] = relationship()
