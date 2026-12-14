"""Add payments and payment webhook events for wallet top-ups.

Revision ID: 7c1a9e2b4d6f
Revises: d1777fae1e0b
Create Date: 2026-12-14

Amounts are integer minor units (paise for INR) with explicit currency.
Wallet crediting happens only from verified provider webhooks in the
payments service; this migration creates storage only. Reversible:
downgrade drops both tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7c1a9e2b4d6f'
down_revision: Union[str, Sequence[str], None] = 'd1777fae1e0b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'payments',
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('wallet_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=True),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('provider_order_id', sa.String(length=64), nullable=False),
        sa.Column('provider_payment_id', sa.String(length=64), nullable=True),
        sa.Column('receipt', sa.String(length=40), nullable=False),
        sa.Column('amount_minor', sa.BigInteger(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('status', sa.Enum('created', 'pending', 'paid', 'failed', 'cancelled', 'expired', 'refunded', name='payment_status', native_enum=False, length=32, validate_strings=True, create_constraint=True), nullable=False),
        sa.Column('idempotency_key', sa.String(length=128), nullable=True),
        sa.Column('failure_reason', sa.String(length=255), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['wallet_id'], ['wallets.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider_order_id', name='uq_payments_provider_order_id'),
        sa.UniqueConstraint('tenant_id', 'idempotency_key', name='uq_payments_tenant_idempotency'),
        sa.UniqueConstraint('receipt', name='uq_payments_receipt'),
        sa.UniqueConstraint('provider_payment_id', name='uq_payments_provider_payment_id'),
        sa.CheckConstraint('amount_minor > 0', name='amount_minor_positive'),
        sa.CheckConstraint('length(currency) = 3', name='currency_length'),
    )
    op.create_index('ix_payments_tenant_id', 'payments', ['tenant_id'])
    op.create_index('ix_payments_wallet_id', 'payments', ['wallet_id'])
    op.create_index('ix_payments_tenant_id_created_at', 'payments', ['tenant_id', 'created_at'])
    op.create_index('ix_payments_status', 'payments', ['status'])

    op.create_table(
        'payment_webhook_events',
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('provider_event_id', sa.String(length=128), nullable=False),
        sa.Column('payment_id', sa.Uuid(), nullable=True),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('provider_order_id', sa.String(length=64), nullable=True),
        sa.Column('provider_payment_id', sa.String(length=64), nullable=True),
        sa.Column('amount_minor', sa.BigInteger(), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=True),
        sa.Column('payment_status', sa.String(length=64), nullable=True),
        sa.Column('signature_verified', sa.Boolean(), nullable=False),
        sa.Column('processed', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'provider_event_id', name='uq_payment_webhook_events_provider_event'),
    )
    op.create_index('ix_payment_webhook_events_payment_id', 'payment_webhook_events', ['payment_id'])


def downgrade() -> None:
    op.drop_index('ix_payment_webhook_events_payment_id', table_name='payment_webhook_events')
    op.drop_table('payment_webhook_events')
    op.drop_index('ix_payments_status', table_name='payments')
    op.drop_index('ix_payments_tenant_id_created_at', table_name='payments')
    op.drop_index('ix_payments_wallet_id', table_name='payments')
    op.drop_index('ix_payments_tenant_id', table_name='payments')
    op.drop_table('payments')
