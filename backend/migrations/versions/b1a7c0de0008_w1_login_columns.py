"""W1 simple login: password hash, lockout counters on users (additive)

Revision ID: b1a7c0de0008
Revises: a9c1e0f00001
Create Date: 2026-12-05 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'b1a7c0de0008'
down_revision = 'a9c1e0f00001'
branch_labels = None
depends_on = None


def upgrade():
    # Additive only: existing users keep working; the first password login sets their hash (claim).
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('password_hash', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('password_set_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('failed_attempts', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('first_failed_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('locked_until')
        batch_op.drop_column('first_failed_at')
        batch_op.drop_column('failed_attempts')
        batch_op.drop_column('password_set_at')
        batch_op.drop_column('password_hash')
