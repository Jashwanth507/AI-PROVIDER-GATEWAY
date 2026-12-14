"""Add spend caps, API-key IP allowlist, and tenant webhooks.

Revision ID: 8f3d2a5b7c9e
Revises: 7c1a9e2b4d6f
Create Date: 2026-12-14

All additions are nullable/new tables: existing rows remain valid
(NULL cap = no cap, NULL allowlist = unrestricted). Downgrade drops the
new tables and columns. Verified upgrade/downgrade/upgrade on disposable
PostgreSQL; NOT applied to production by this change.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8f3d2a5b7c9e'
down_revision: Union[str, Sequence[str], None] = '7c1a9e2b4d6f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('api_keys', sa.Column('daily_spend_cap', sa.Numeric(precision=18, scale=6), nullable=True))
    op.add_column('api_keys', sa.Column('monthly_spend_cap', sa.Numeric(precision=18, scale=6), nullable=True))
    op.add_column('api_keys', sa.Column('allowed_ips', sa.JSON(), nullable=True))
    op.add_column('tenants', sa.Column('monthly_spend_cap', sa.Numeric(precision=18, scale=6), nullable=True))

    op.create_table(
        'tenant_webhooks',
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('url', sa.String(length=2048), nullable=False),
        sa.Column('secret', sa.String(length=128), nullable=False),
        sa.Column('events', sa.JSON(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tenant_webhooks_tenant_enabled', 'tenant_webhooks', ['tenant_id', 'enabled'])

    op.create_table(
        'webhook_deliveries',
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('endpoint_id', sa.Uuid(), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('dedup_key', sa.String(length=255), nullable=True),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.String(length=255), nullable=True),
        sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['endpoint_id'], ['tenant_webhooks.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('endpoint_id', 'dedup_key', name='uq_webhook_deliveries_endpoint_dedup'),
    )
    op.create_index('ix_webhook_deliveries_tenant_created', 'webhook_deliveries', ['tenant_id', 'created_at'])
    op.create_index('ix_webhook_deliveries_endpoint_id', 'webhook_deliveries', ['endpoint_id'])


def downgrade() -> None:
    op.drop_index('ix_webhook_deliveries_endpoint_id', table_name='webhook_deliveries')
    op.drop_index('ix_webhook_deliveries_tenant_created', table_name='webhook_deliveries')
    op.drop_table('webhook_deliveries')
    op.drop_index('ix_tenant_webhooks_tenant_enabled', table_name='tenant_webhooks')
    op.drop_table('tenant_webhooks')
    op.drop_column('tenants', 'monthly_spend_cap')
    op.drop_column('api_keys', 'allowed_ips')
    op.drop_column('api_keys', 'monthly_spend_cap')
    op.drop_column('api_keys', 'daily_spend_cap')
