"""W13: indexes on hot foreign keys and filter columns (additive; see app/models/indexes.py)

Revision ID: f7a1c0de0011
Revises: d5a1c0de0010
Create Date: 2026-12-05 22:00:00
"""
from alembic import op


revision = 'f7a1c0de0011'
down_revision = 'd5a1c0de0010'
branch_labels = None
depends_on = None

# (index name, table, columns): the same set as app.models.indexes.HOT_INDEXES, so `alembic check` sees no drift.
INDEXES = (
    ('ix_agent_runs_project_subject_started', 'agent_runs', ['project_id', 'subject_key', 'started_at']),
    ('ix_items_package_id', 'items', ['package_id']),
    ('ix_documents_package_id', 'documents', ['package_id']),
    ('ix_bids_package_id', 'bids', ['package_id']),
    ('ix_invites_package_id', 'invites', ['package_id']),
    ('ix_passport_events_project_item', 'passport_events', ['project_id', 'item_id']),
    ('ix_passport_events_package_id', 'passport_events', ['package_id']),
    ('ix_alerts_project_id', 'alerts', ['project_id']),
    ('ix_decisions_project_status', 'decisions', ['project_id', 'status']),
    ('ix_project_members_user_id', 'project_members', ['user_id']),
    ('ix_chunks_project_id', 'chunks', ['project_id']),
    ('ix_ask_messages_session_id', 'ask_messages', ['session_id']),
    ('ix_vendor_checks_vendor_id', 'vendor_checks', ['vendor_id']),
)


def upgrade():
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols, unique=False)


def downgrade():
    for name, table, _cols in reversed(INDEXES):
        op.drop_index(name, table_name=table)
