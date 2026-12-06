"""Console: who made each AI call (llm_calls.user_id / project_id), state/region on usage events, and a sign-in log
(additive only: new nullable columns and one new table)

Revision ID: b3c4d0de0013
Revises: a8b2c0de0012
Create Date: 2026-12-06 20:00:00
"""
import sqlalchemy as sa
from alembic import op


revision = 'b3c4d0de0013'
down_revision = 'a8b2c0de0012'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('llm_calls', sa.Column('user_id', sa.String(length=32), nullable=True))
    op.add_column('llm_calls', sa.Column('project_id', sa.String(length=32), nullable=True))
    op.add_column('usage_events', sa.Column('region', sa.String(length=80), nullable=True))
    op.create_table(
        'sign_in_events',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=True),
        sa.Column('method', sa.String(length=20), nullable=False),
        sa.Column('country', sa.String(length=60), nullable=True),
        sa.Column('region', sa.String(length=80), nullable=True),
        sa.Column('city', sa.String(length=80), nullable=True),
        sa.Column('ip_trunc', sa.String(length=60), nullable=True),
        sa.Column('device', sa.String(length=20), nullable=True),
        sa.Column('os', sa.String(length=40), nullable=True),
        sa.Column('browser', sa.String(length=40), nullable=True),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_sign_in_events_at', 'sign_in_events', ['at'], unique=False)


def downgrade():
    op.drop_index('ix_sign_in_events_at', table_name='sign_in_events')
    op.drop_table('sign_in_events')
    with op.batch_alter_table('usage_events') as b:
        b.drop_column('region')
    with op.batch_alter_table('llm_calls') as b:
        b.drop_column('project_id')
        b.drop_column('user_id')
