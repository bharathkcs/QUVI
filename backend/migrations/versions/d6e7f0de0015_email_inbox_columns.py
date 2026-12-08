"""Intake inbox: attachments, body excerpt, filed bid and a note on email_messages (TRACK03 Step 2; additive columns)

Revision ID: d6e7f0de0015
Revises: c4d5e0de0014
Create Date: 2026-12-07 12:00:00
"""
import sqlalchemy as sa
from alembic import op


revision = 'd6e7f0de0015'
down_revision = 'c4d5e0de0014'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('email_messages', sa.Column('attachments', sa.JSON(), nullable=True))
    op.add_column('email_messages', sa.Column('body_excerpt', sa.Text(), nullable=True))
    op.add_column('email_messages', sa.Column('bid_id', sa.String(length=32), nullable=True))
    op.add_column('email_messages', sa.Column('note', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('email_messages') as b:
        b.drop_column('note')
        b.drop_column('bid_id')
        b.drop_column('body_excerpt')
        b.drop_column('attachments')
