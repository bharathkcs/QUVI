"""SQLAlchemy 2.0 models (spec section 7.1 to 7.6, 22.6), split by domain.

Every name that used to be importable from the single-file `app/models.py`
is re-exported here, so `from app.models import X` keeps working for app code,
tests, scripts and Alembic (`migrations/env.py` imports `Base` from here, and
importing this package registers every table on `Base.metadata`).

Modules: base (Base, ids, Embedding type), identity, projects, documents,
vendors, agents, ai, messaging, admin.
"""
from __future__ import annotations

# Incidental names the old module exposed through its own imports; kept so no import breaks.
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.models.admin import (
    AdminAccess,
    AdminSession,
    AnalyticsSession,
    Announcement,
    AuditLog,
    ConfigEntry,
    ConfigHistory,
    ContentString,
    ContentTemplate,
    NavItem,
    SettingRow,
    SignInEvent,
    UsageEvent,
)
from app.models.agents import (
    AgentRun,
    Alert,
    AlternativeRow,
    ClauseResult,
    Decision,
    DecisionInput,
    LeadTimePrediction,
    LevelingLine,
    LevelingRun,
    PassportEvent,
    RequirementCheck,
    RiskRun,
    SubmittalReview,
    WatchEventRow,
)
from app.models.ai import AskMessage, AskSession, Correction, LlmCall, MlModel
from app.models.base import EMBEDDING_DIM, Base, Embedding, new_id, now
from app.models.documents import ChunkRow, Document, EvidenceRow, Extraction
from app.models.identity import Integration, SecretRow, User
from app.models.jobs import Job
from app.models.messaging import OutboxEvent, OutboxMessage
from app.models.projects import GeoPoint, Item, ItemAlias, Package, Project, ProjectMember, RouteRow, ScheduleLink
from app.models.vendors import (
    Bid,
    Certificate,
    Clarification,
    EmailMessage,
    Invite,
    Vendor,
    VendorAssessment,
    VendorCheck,
    VendorContact,
    VendorDeliveryHistory,
)
from app.models import indexes as _hot_indexes  # noqa: E402,F401  # W13: registers HOT_INDEXES on Base.metadata

__all__ = [
    "VendorDeliveryHistory",
    # base
    "Base", "EMBEDDING_DIM", "Embedding", "new_id", "now",
    # identity
    "Integration", "SecretRow", "User",
    # background jobs
    "Job",
    # projects
    "GeoPoint", "Item", "ItemAlias", "Package", "Project", "ProjectMember", "RouteRow", "ScheduleLink",
    # documents
    "ChunkRow", "Document", "EvidenceRow", "Extraction",
    # vendors and bids
    "Bid", "Certificate", "Clarification", "EmailMessage", "Invite", "Vendor", "VendorAssessment",
    "VendorCheck", "VendorContact",
    # agents
    "AgentRun", "Alert", "AlternativeRow", "ClauseResult", "Decision", "DecisionInput", "LeadTimePrediction",
    "LevelingLine", "LevelingRun", "PassportEvent", "RequirementCheck", "RiskRun", "SubmittalReview",
    "WatchEventRow",
    # ai
    "AskMessage", "AskSession", "Correction", "LlmCall", "MlModel",
    # messaging
    "OutboxEvent", "OutboxMessage",
    # admin
    "AdminAccess", "AdminSession", "AnalyticsSession", "Announcement", "AuditLog", "ConfigEntry",
    "ConfigHistory", "ContentString", "ContentTemplate", "NavItem", "SettingRow", "SignInEvent", "UsageEvent",
    # incidental re-exports from the old single-file module
    "JSON", "Boolean", "Date", "DateTime", "DeclarativeBase", "Float", "ForeignKey", "Index", "Integer",
    "Mapped", "Numeric", "String", "Text", "TypeDecorator", "UniqueConstraint", "date", "datetime",
    "mapped_column", "timezone", "uuid",
]
