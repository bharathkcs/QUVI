"""Background jobs table (TRACK03 gap plan, Step 1; additive: one new table)

Revision ID: c4d5e0de0014
Revises: b3c4d0de0013
Create Date: 2026-12-07 10:00:00
"""
import sqlalchemy as sa
from alembic import op


revision = 'c4d5e0de0014'
down_revision = 'b3c4d0de0013'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'jobs',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('project_id', sa.String(length=32), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('target', sa.String(length=160), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('progress', sa.Float(), nullable=False),
        sa.Column('step', sa.String(length=120), nullable=True),
        sa.Column('params', sa.JSON(), nullable=True),
        sa.Column('result', sa.JSON(), nullable=True),
        sa.Column('result_ref', sa.String(length=160), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('idempotency_key', sa.String(length=160), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('created_by', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('idempotency_key'),
    )
    op.create_index('ix_jobs_project_id', 'jobs', ['project_id'], unique=False)
    op.create_index('ix_jobs_status', 'jobs', ['status'], unique=False)


def downgrade():
    op.drop_index('ix_jobs_status', table_name='jobs')
    op.drop_index('ix_jobs_project_id', table_name='jobs')
    op.drop_table('jobs')
