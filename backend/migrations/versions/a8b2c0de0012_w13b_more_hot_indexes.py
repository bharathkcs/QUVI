"""W13b: more indexes on foreign keys the agent screens read by (additive; see app/models/indexes.py)

Revision ID: a8b2c0de0012
Revises: f7a1c0de0011
Create Date: 2026-12-06 04:00:00
"""
from alembic import op


revision = 'a8b2c0de0012'
down_revision = 'f7a1c0de0011'
branch_labels = None
depends_on = None

# Same set as the second half of app.models.indexes.HOT_INDEXES, so `alembic check` sees no drift.
INDEXES = (
    ('ix_documents_item_id', 'documents', ['item_id']),
    ('ix_extractions_document_id', 'extractions', ['document_id']),
    ('ix_evidence_run_id', 'evidence', ['run_id']),
    ('ix_evidence_doc_id', 'evidence', ['doc_id']),
    ('ix_leveling_runs_package_id', 'leveling_runs', ['package_id']),
    ('ix_leveling_lines_run_id', 'leveling_lines', ['leveling_run_id']),
    ('ix_submittal_reviews_item_id', 'submittal_reviews', ['item_id']),
    ('ix_requirement_checks_review_id', 'requirement_checks', ['review_id']),
    ('ix_clause_results_clause_id', 'clause_results', ['clause_id']),
    ('ix_lead_time_predictions_item_id', 'lead_time_predictions', ['item_id']),
    ('ix_risk_runs_item_id', 'risk_runs', ['item_id']),
    ('ix_alternatives_item_id', 'alternatives', ['item_id']),
    ('ix_vendor_assessments_package_id', 'vendor_assessments', ['package_id']),
    ('ix_vendor_assessments_vendor_id', 'vendor_assessments', ['vendor_id']),
    ('ix_clarifications_package_id', 'clarifications', ['package_id']),
    ('ix_email_messages_project_id', 'email_messages', ['project_id']),
    ('ix_vendor_delivery_history_project_id', 'vendor_delivery_history', ['project_id']),
    ('ix_ask_sessions_project_user', 'ask_sessions', ['project_id', 'user_id']),
)


def upgrade():
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols, unique=False)


def downgrade():
    for name, table, _cols in reversed(INDEXES):
        op.drop_index(name, table_name=table)
