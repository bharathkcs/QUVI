"""W13 indexes on hot foreign keys and filter columns (migration f7a1c0de0011, additive).

Declared here, next to the models, so `create_all` (dev, tests) builds them and `alembic check` sees no drift. Each one
backs a query on the request path:

- agent_runs (project_id, subject_key, started_at): `workflow.latest_run`, called by nearly every read endpoint
  (items list, item, risk, answer, clauses); without it each call scanned every agent run of every project.
- items.package_id, documents.package_id, bids.package_id, invites.package_id: per-package screens and submittal lookups.
- passport_events (project_id, item_id) and package_id: the item passport timeline.
- alerts.project_id, decisions (project_id, status): home alerts and pending decisions.
- project_members.user_id: "my projects" (the primary key starts with project_id, so it cannot serve this).
- chunks.project_id, ask_messages.session_id: Ask why index sync and conversation memory.
- vendor_checks.vendor_id: vendor detail.
"""
from __future__ import annotations

from sqlalchemy import Index

from app.models.agents import (AgentRun, Alert, AlternativeRow, ClauseResult, Decision, LeadTimePrediction, LevelingLine, LevelingRun,
                               PassportEvent, RequirementCheck, RiskRun, SubmittalReview)
from app.models.ai import AskMessage, AskSession
from app.models.documents import ChunkRow, Document, EvidenceRow, Extraction
from app.models.projects import Item, ProjectMember
from app.models.vendors import (Bid, Clarification, EmailMessage, Invite, VendorAssessment, VendorCheck,
                                VendorDeliveryHistory)

HOT_INDEXES: tuple[Index, ...] = (
    Index("ix_agent_runs_project_subject_started", AgentRun.project_id, AgentRun.subject_key, AgentRun.started_at),
    Index("ix_items_package_id", Item.package_id),
    Index("ix_documents_package_id", Document.package_id),
    Index("ix_bids_package_id", Bid.package_id),
    Index("ix_invites_package_id", Invite.package_id),
    Index("ix_passport_events_project_item", PassportEvent.project_id, PassportEvent.item_id),
    Index("ix_passport_events_package_id", PassportEvent.package_id),
    Index("ix_alerts_project_id", Alert.project_id),
    Index("ix_decisions_project_status", Decision.project_id, Decision.status),
    Index("ix_project_members_user_id", ProjectMember.user_id),
    Index("ix_chunks_project_id", ChunkRow.project_id),
    Index("ix_ask_messages_session_id", AskMessage.session_id),
    Index("ix_vendor_checks_vendor_id", VendorCheck.vendor_id),
    # W13b (migration a8b2c0de0012): per-item and per-package agent result lookups
    Index("ix_documents_item_id", Document.item_id),
    Index("ix_extractions_document_id", Extraction.document_id),
    Index("ix_evidence_run_id", EvidenceRow.run_id),
    Index("ix_evidence_doc_id", EvidenceRow.doc_id),
    Index("ix_leveling_runs_package_id", LevelingRun.package_id),
    Index("ix_leveling_lines_run_id", LevelingLine.leveling_run_id),
    Index("ix_submittal_reviews_item_id", SubmittalReview.item_id),
    Index("ix_requirement_checks_review_id", RequirementCheck.review_id),
    Index("ix_clause_results_clause_id", ClauseResult.clause_id),
    Index("ix_lead_time_predictions_item_id", LeadTimePrediction.item_id),
    Index("ix_risk_runs_item_id", RiskRun.item_id),
    Index("ix_alternatives_item_id", AlternativeRow.item_id),
    Index("ix_vendor_assessments_package_id", VendorAssessment.package_id),
    Index("ix_vendor_assessments_vendor_id", VendorAssessment.vendor_id),
    Index("ix_clarifications_package_id", Clarification.package_id),
    Index("ix_email_messages_project_id", EmailMessage.project_id),
    Index("ix_vendor_delivery_history_project_id", VendorDeliveryHistory.project_id),
    Index("ix_ask_sessions_project_user", AskSession.project_id, AskSession.user_id),
)
