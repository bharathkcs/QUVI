"""W7: app/models.py was split into the app/models/ package.

These tests pin the public surface of the old single module so that
`from app.models import X` keeps working everywhere (app code, tests,
scripts and Alembic migrations), and that the schema did not change.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import app.models as models_pkg

# Table count of Base.metadata measured on the single-file module before the split.
EXPECTED_TABLE_COUNT = 60  # +vendor_delivery_history (A5 delivery-history import), +sign_in_events (console sign-in log), +jobs (TRACK03 Step 1)
MAX_MODULE_LINES = 400

# Every model class / helper importable from the old app/models.py.
DOMAIN_NAMES = (
    "AdminAccess", "AdminSession", "AgentRun", "Alert", "AlternativeRow", "AnalyticsSession",
    "Announcement", "AskMessage", "AskSession", "AuditLog", "Base", "Bid", "Certificate", "ChunkRow",
    "Clarification", "ClauseResult", "ConfigEntry", "Job", "ConfigHistory", "ContentString", "ContentTemplate",
    "Correction", "Decision", "DecisionInput", "Document", "EMBEDDING_DIM", "EmailMessage", "Embedding",
    "EvidenceRow", "Extraction", "GeoPoint", "Integration", "Invite", "Item", "ItemAlias",
    "LeadTimePrediction", "LevelingLine", "LevelingRun", "LlmCall", "MlModel", "NavItem", "OutboxEvent",
    "OutboxMessage", "Package", "PassportEvent", "Project", "ProjectMember", "RequirementCheck", "RiskRun",
    "RouteRow", "ScheduleLink", "SecretRow", "SettingRow", "SubmittalReview", "UsageEvent", "User",
    "Vendor", "VendorAssessment", "VendorCheck", "VendorContact", "WatchEventRow", "new_id", "now",
)

# Names the old module exposed only because it imported them at module level.
INCIDENTAL_NAMES = (
    "Boolean", "Date", "DateTime", "DeclarativeBase", "Float", "ForeignKey", "Index", "Integer", "JSON",
    "Mapped", "Numeric", "String", "Text", "TypeDecorator", "UniqueConstraint", "date", "datetime",
    "mapped_column", "timezone", "uuid",
)


def test_models_is_a_package() -> None:
    assert hasattr(models_pkg, "__path__"), "app.models should be a package, not a single module"


def test_every_old_public_name_is_importable() -> None:
    missing = [name for name in DOMAIN_NAMES + INCIDENTAL_NAMES if not hasattr(models_pkg, name)]
    assert missing == []


def test_domain_names_are_declared_in_dunder_all() -> None:
    exported = set(getattr(models_pkg, "__all__", ()))
    assert set(DOMAIN_NAMES) <= exported


def test_table_count_unchanged() -> None:
    assert len(models_pkg.Base.metadata.tables) == EXPECTED_TABLE_COUNT


def test_every_model_class_shares_one_metadata() -> None:
    for name in DOMAIN_NAMES:
        obj = getattr(models_pkg, name)
        if isinstance(obj, type) and issubclass(obj, models_pkg.Base) and obj is not models_pkg.Base:
            assert obj.__table__.metadata is models_pkg.Base.metadata, name


def test_submodules_are_small_and_importable() -> None:
    pkg_dir = Path(models_pkg.__file__).parent
    modules = sorted(p for p in pkg_dir.glob("*.py"))
    assert len(modules) > 3
    for path in modules:
        importlib.import_module(f"app.models.{path.stem}" if path.stem != "__init__" else "app.models")
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        assert line_count < MAX_MODULE_LINES, f"{path.name} has {line_count} lines"
