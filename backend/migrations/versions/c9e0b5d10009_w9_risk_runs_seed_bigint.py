"""W9 dialect fix: risk_runs.seed INTEGER -> BIGINT (A7 seeds are unsigned 32-bit; PostgreSQL int4 overflowed)

Widening only: every existing value fits, nothing is dropped.

Revision ID: c9e0b5d10009
Revises: b1a7c0de0008
Create Date: 2026-12-05 19:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'c9e0b5d10009'
down_revision = 'b1a7c0de0008'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('risk_runs', schema=None) as batch_op:
        batch_op.alter_column('seed', existing_type=sa.Integer(), type_=sa.BigInteger(), existing_nullable=True)


def downgrade():
    # Only safe while every stored seed fits in int4; used by the migration round-trip test on an empty database.
    with op.batch_alter_table('risk_runs', schema=None) as batch_op:
        batch_op.alter_column('seed', existing_type=sa.BigInteger(), type_=sa.Integer(), existing_nullable=True)
