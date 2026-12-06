"""W5: per-vendor delivery history table and items.install_days (additive)

Revision ID: d5a1c0de0010
Revises: c9e0b5d10009
Create Date: 2026-12-05 20:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'd5a1c0de0010'
down_revision = 'c9e0b5d10009'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'vendor_delivery_history',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('vendor_key', sa.String(length=200), nullable=False),
        sa.Column('vendor_name', sa.String(length=200), nullable=False),
        sa.Column('project_id', sa.String(length=32), nullable=True),
        sa.Column('item_code', sa.String(length=40), nullable=True),
        sa.Column('category', sa.String(length=80), nullable=True),
        sa.Column('quoted_weeks', sa.Float(), nullable=False),
        sa.Column('actual_weeks', sa.Float(), nullable=False),
        sa.Column('order_date', sa.Date(), nullable=True),
        sa.Column('delivered_on', sa.Date(), nullable=True),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_vendor_delivery_history_vendor_key', 'vendor_delivery_history', ['vendor_key'])
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('install_days', sa.Float(), nullable=True))


def downgrade():
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('install_days')
    op.drop_index('ix_vendor_delivery_history_vendor_key', table_name='vendor_delivery_history')
    op.drop_table('vendor_delivery_history')
