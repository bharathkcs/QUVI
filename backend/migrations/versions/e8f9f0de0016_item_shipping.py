"""Delivery tracking: carrier ETA, its source and tracking details on items (TRACK03 Step 10; additive columns)

Revision ID: e8f9f0de0016
Revises: d6e7f0de0015
Create Date: 2026-12-07 18:00:00
"""
import sqlalchemy as sa
from alembic import op


revision = 'e8f9f0de0016'
down_revision = 'd6e7f0de0015'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('items', sa.Column('shipped_eta', sa.Date(), nullable=True))
    op.add_column('items', sa.Column('eta_source', sa.String(length=300), nullable=True))
    op.add_column('items', sa.Column('tracking', sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table('items') as b:
        b.drop_column('tracking')
        b.drop_column('eta_source')
        b.drop_column('shipped_eta')
