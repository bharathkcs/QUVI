"""Runtime configuration registry (spec 22.4).

Every setting is declared once here with type, default, range/options, category,
description and, for some, the environment variable that supplies its default. Precedence: console value
(config_entries) > environment variable > code default, so a console change always wins and needs no redeploy. Every change writes an audit
row with before/after and can be reverted (AC-AD-05). Values outside the range
are rejected (AC-AD-06)."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import logging
import os
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.errors import DB_ERRORS
from app.models import AuditLog, ConfigEntry, ConfigHistory, now

if TYPE_CHECKING:
    from jinja2.sandbox import SandboxedEnvironment

log = logging.getLogger("runtime_config")

AGENTS = {"A1": "Bid Inbox", "A2": "Vendor Trust", "A3": "Bid Leveling", "A4": "Submittal Check", "A5": "Lead Time",
          "A6": "Global Watch", "A7": "Delivery Risk", "A8": "Alternatives", "A9": "Vendor Discovery"}


@dataclass
class Setting:
    key: str
    type: str                      # bool | int | float | str | enum | list | text
    default: object
    category: str
    description: str
    min: float | None = None
    max: float | None = None
    options: list[Any] | None = None
    locked_env: str | None = None  # env var used as the default when the console has no value (never a lock)
    public: bool = False           # included in GET /runtime-config
    secret: bool = False


REGISTRY: dict[str, Setting] = {}


def _r(*a: Any, **k: Any) -> None:
    s = Setting(*a, **k)
    REGISTRY[s.key] = s


for c, n in AGENTS.items():
    _r(f"agents.{c}.mode", "enum", "enabled", "Agents", f"{n}: enabled, paused, manual only, or disabled",
       options=["enabled", "paused", "manual", "disabled"], public=True)
_r("agents.A1.poll_seconds", "int", 120, "Agents", "Bid Inbox mailbox poll interval (s)", 30, 3600)
_r("agents.A2.recheck_days", "int", 30, "Agents", "Vendor Trust re-check age before award (days)", 1, 365)
_r("agents.A3.anomaly_z", "float", 3.5, "Agents", "Price anomaly robust-z threshold", 2.0, 10.0)
_r("agents.A5.allow_ml", "bool", True, "Agents", "Allow the ML lead-time method (only if it passed its gate)")
_r("agents.A2.ai_email_drafts", "bool", False, "Agents",
   "Supplier checks: let the AI write the onboarding emails (off: ready-made templates, no AI cost)")
_r("agents.A6.poll_minutes", "int", 1440, "Agents", "Global Watch poll interval (min); 1440 = once a day", 5, 1440)
_r("agents.A6.max_run_seconds", "int", 60, "Agents", "Longest a Global Watch run may take (seconds)", 10, 600)
_r("agents.A6.use_ai", "bool", False, "Agents", "Global Watch may use the AI to sort news (off: built-in rules only, no AI cost)")
_r("agents.A6.radius_km", "int", 150, "Agents", "Watch radius around each place (km)", 10, 2000)
_r("agents.A7.simulations", "int", 10000, "Agents", "Monte Carlo simulations per item", 1000, 100000)
_r("agents.A8.trigger_p_late", "float", 0.60, "Agents", "Late chance that triggers Alternatives", 0.0, 1.0)
for f, d in [("ask_why", "Ask why"), ("bid_links", "Bid links and vendor portal"), ("email_intake", "Email intake"),
             ("global_watch", "Global Watch"), ("alternatives", "Alternatives"), ("what_if", "What if"), ("demo_project", "Demo project"),
             ("project_export", "Project export"), ("sms", "SMS/WhatsApp alerts"), ("voice", "Voice call alerts"), ("analytics", "Usage analytics"),
             # user-facing modules (console > Features): off = hidden from menus and Home, its page says so, its API answers 403
             ("packages", "Packages & bids"), ("items", "Equipment tracker"), ("supplier_check", "Upload / check supplier file"),
             ("tour", "Guided tour")]:
    _r(f"features.{f}", "bool", True, "Features", d, public=True)
_r("confidence.auto", "float", 0.80, "Rules and thresholds", "Confidence for 'high' band", 0.0, 1.0)
_r("confidence.review", "float", 0.60, "Rules and thresholds", "Confidence for 'medium' band", 0.0, 1.0)
_r("alerts.min_independent_sources", "int", 2, "Rules and thresholds", "Sources needed before severity >= 8 alerts", 1, 5)
_r("alerts.push_min_severity", "int", 8, "Rules and thresholds", "Severity for email + SMS", 6, 10)
_r("alerts.voice_min_severity", "int", 10, "Rules and thresholds", "Severity for a voice call", 8, 10)
_r("alerts.dedup_hours", "int", 6, "Rules and thresholds", "De-duplicate alerts per event group (h)", 1, 72)
_r("uploads.max_mb", "int", 50, "Rules and thresholds", "Max upload size (MB)", 1, 500)
_r("content.welcome_notice", "text", "We store your name and email to keep your projects separate, and record how the product is used "
   "(pages, device, approximate location) to improve it.", "Content", "Welcome card notice", public=True)
_r("content.privacy_url", "str", "/privacy", "Content", "Privacy notice link", public=True)
_r("content.banner", "text", "", "Content", "Announcement banner (empty = none)", public=True)
_r("content.product_name", "str", "QUVI", "Menus and screens", "Product name", public=True)
_r("ui.nav", "list", [{"key": "home", "label": "Home", "visible": True}, {"key": "packages", "label": "Packages and bids", "visible": True},
                      {"key": "inbox", "label": "Intake inbox", "visible": True},
                      {"key": "items", "label": "Items", "visible": True}, {"key": "alerts", "label": "Alerts", "visible": True},
                      {"key": "agents", "label": "Agents", "visible": True},
                      {"key": "activity", "label": "Activity log", "visible": True}, {"key": "ask", "label": "Ask", "visible": True},
                      {"key": "settings", "label": "Settings", "visible": True}], "Menus and screens", "Left panel items", public=True)
_r("ui.default_theme", "enum", "system", "Menus and screens", "Default theme", options=["light", "dark", "system"], public=True)
# Site colour theme (console > Colours). Names match web/lib/palettes.ts; "custom" uses ui.custom_colors.
PALETTES = ["quvi", "ocean", "royal", "sunset", "berry", "forest", "teal", "ruby", "gold", "slate", "orange", "custom"]
PALETTE_PARTS = ("action", "primary", "shell")        # buttons, highlights and selection, brand band and menu header
_HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_r("ui.palette", "enum", "quvi", "Look and colours", "Colour theme for everyone", options=PALETTES, public=True)
_r("ui.custom_colors", "dict", {"action": "#237a43", "primary": "#4f46e5", "shell": "#1e1b4b"}, "Look and colours",
   "Custom colours (used when the colour theme is 'custom')", public=True)
_r("ui.lock_palette", "bool", False, "Look and colours", "Everyone sees the site colours (hides the personal colour choice)",
   public=True)
_r("templates.invite_v1.subject", "str", "Request for quotation {rfq_ref}: {title}, deadline {deadline}", "Templates", "Invitation subject")
_r("templates.invite_v1.body", "text", "Dear {vendor},\n\nYou are invited to quote for {title} ({rfq_ref}).\nSubmit your bid here: {link}\n"
   "Deadline: {deadline}\n\nRegards,\n{sender}", "Templates", "Invitation body")
for name, subj, body, _vars in [
    ("reminder_v1", "Reminder: {rfq_ref} {title}", "Dear {vendor},\n\nA friendly reminder that bids for {title} close on {deadline}. "
     "Please use the link in our invitation.\n\nRegards,\n{sender}", ["rfq_ref", "title", "deadline", "vendor", "sender"]),
    ("receipt_v1", "Receipt {receipt_no}: {rfq_ref}", "We received your bid (version {version}) for {title} at {received_at}. Receipt number "
     "{receipt_no}. You may replace it before the deadline.", ["receipt_no", "rfq_ref", "title", "version", "received_at"]),
    ("clarification_v1", "Clarification for {rfq_ref}", "Q: {question}\nA: {answer}", ["rfq_ref", "question", "answer"]),
    ("alert_v1", "Severity {severity}: {location}", "{message}", ["severity", "location", "message"]),
]:
    _r(f"templates.{name}.subject", "str", subj, "Templates", f"{name} subject")
    _r(f"templates.{name}.body", "text", body, "Templates", f"{name} body")
_r("templates.alert_sms_v1.body", "text", "{message}", "Templates", "Alert SMS/WhatsApp/voice text")
_r("places.geo_points", "list", None, "Places and routes", "Ports, chokepoints and cities with aliases (empty = config/geo_points.yaml)")
_r("places.lanes", "list", None, "Places and routes", "Sea lanes with transit days and alternatives (empty = config/lanes.yaml)")
_r("ai.mode", "enum", "none", "AI models", "LLM mode (none/off = rules only, no model calls)",
   options=["none", "off", "cloud", "local", "hybrid"], locked_env="LLM_MODE")
_r("ai.monthly_budget_usd", "float", 0.0, "AI models", "Monthly LLM budget cap (USD, 0 = no cap)", 0, 100000)
for _role in ("REASONING", "EXTRACTION", "FAST", "VISION", "JUDGE"):
    _r(f"ai.model.{_role}", "str", "", "AI models", f"Model for the {_role} role (empty = LLM_MODEL_{_role} from the environment)")
_r("ai.fallback_model", "str", "", "AI models", "Fallback model used after the primary fails (empty = LLM_FALLBACK_MODEL)")
_r("ai.prompt_versions", "dict", {}, "AI models", "Active prompt version per prompt name (only versions that passed golden tests)")
from app.llm.activities import ACTIVITIES as _ACTIVITIES  # noqa: E402  # one list for the router and the console

for _act in _ACTIVITIES:
    if _act.switch.startswith("ai.use."):
        _r(_act.switch, "bool", _act.default, "AI models", f"Use the AI for: {_act.label} (off: {_act.when_off})",
           locked_env=_act.env)
    _r(f"ai.activity_model.{_act.key}", "str", "", "AI models", f"Model for: {_act.label} (empty = the model for its job)")
_r("ai.credit_usd", "float", 0.0, "AI models", "Credit you loaded at the AI provider (USD), to show what is left", 0, 100000)
_r("ai.credit_since", "str", "", "AI models", "Date that credit was loaded (YYYY-MM-DD); spend is counted from then")
_r("features.supplier_search", "bool", False, "Features", "Supplier search (find new suppliers)", public=True,
   locked_env="VENDOR_DISCOVERY")
_r("features.gmail_connect", "bool", False, "Features", "Connect your Gmail (read supplier emails automatically)", public=True)
_r("admins.full", "list", [], "Admins", "Extra admin emails added in the console (full access)")
_r("admins.view", "list", [], "Admins", "Extra admin emails added in the console (view only)")
_r("intake.gmail_backfill_days", "int", 90, "Email intake", "When Gmail is connected, read supplier emails from this many past days", 0, 365)
_r("ai.temperature.extraction", "float", 0.0, "AI models", "Extraction and answer temperature (locked at 0, NFR-12)", 0.0, 0.0)
_r("maintenance.on", "bool", False, "Maintenance", "Maintenance mode (read-only)", public=True)
_r("maintenance.message", "text", "Maintenance in progress; changes are paused.", "Maintenance", "Maintenance banner", public=True)
_r("ui.home_widgets", "list", [{"key": "needs_you", "visible": True}, {"key": "agent_status", "visible": True},
                              {"key": "top_risks", "visible": True}, {"key": "since_yesterday", "visible": True}],
   "Menus and screens", "Home widgets (order and visibility)", public=True)
_r("ui.default_language", "enum", "en", "Menus and screens", "Default language", options=["en", "ta", "hi"], public=True)
_r("watch.keywords", "list", None, "Places and routes", "Watch risk keywords for news queries (empty = config/watch.yaml)")
_r("watch.extra_rss_feeds", "list", [], "Places and routes", "Extra RSS/Atom feeds to watch (https URLs)")
_r("watch.gust_kmh_severity_6", "int", 90, "Places and routes", "Wind gust (km/h) that creates a severity-6 weather event", 30, 250)
_r("watch.gust_kmh_severity_8", "int", 120, "Places and routes", "Wind gust (km/h) that creates a severity-8 weather event", 30, 300)

_TV = {"invite_v1": {"rfq_ref", "title", "deadline", "vendor", "link", "sender"},
       "reminder_v1": {"rfq_ref", "title", "deadline", "vendor", "sender"},
       "receipt_v1": {"receipt_no", "rfq_ref", "title", "version", "received_at"},
       "clarification_v1": {"rfq_ref", "question", "answer"}, "alert_v1": {"severity", "location", "message"}, "alert_sms_v1": {"message"}}
TEMPLATE_VARS = {f"templates.{n}.{part}": v for n, v in _TV.items() for part in ("subject", "body")}
SAMPLE = {
    "rfq_ref": "RFQ-SWG-01",
    "title": "MV Switchgear 15 kV",
    "deadline": "20 Dec 2026 18:00 IST",
    "vendor": "Vendor C Power Systems (synthetic)",
    "link": "https://desk.example.com/b/<token>",
    "sender": "Priya",
    "receipt_no": "RCPT-SWG-01-003-v1-ABC123",
    "version": 1,
    "received_at": "04 Dec 2026 10:15",
    "question": "Is freight to site included?",
    "answer": "Yes, FOR site.",
    "severity": 9,
    "location": "Bab-el-Mandeb Strait",
    "message": "Severity 9: container lines pause transits (2 sources). Affects CH-03.",
}


_JENV = None


def jinja_env() -> SandboxedEnvironment:
    """Sandboxed Jinja2 (22.3 Templates): no attribute access to internals, unknown variables are errors."""
    global _JENV
    if _JENV is None:
        from jinja2 import StrictUndefined
        from jinja2.sandbox import SandboxedEnvironment

        _JENV = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    return _JENV


def validate_jinja_template(name: str, subject: str | None, body: str) -> None:
    from jinja2 import TemplateSyntaxError, meta

    allowed = _TV.get(name)
    if allowed is None:
        raise ConfigError(f"Unknown template '{name}'.")
    used: set[str] = set()
    for part in (subject or "", body):
        try:
            used |= meta.find_undeclared_variables(jinja_env().parse(part))
        except TemplateSyntaxError as e:
            raise ConfigError(f"Template syntax error: {e.message}") from e
    bad = used - allowed
    if bad:
        raise ConfigError(f"Unknown template variable(s): {', '.join(sorted(bad))}. Allowed: {', '.join(sorted(allowed))}.")


def active_template(db: Session, name: str) -> Any:
    try:
        from sqlalchemy import select
        from app.models import ContentTemplate

        if db is None:  # callers without a session still get the admin's edited template
            from sqlalchemy.orm import sessionmaker
            from app.db import get_engine

            with sessionmaker(get_engine(), expire_on_commit=False)() as s:
                row = s.scalar(
                    select(ContentTemplate)
                    .where(ContentTemplate.name == name, ContentTemplate.active.is_(True))
                    .order_by(ContentTemplate.version.desc())
                    .limit(1)
                )
                if row is not None:
                    s.expunge(row)
                return row
        return db.scalar(
            select(ContentTemplate)
            .where(ContentTemplate.name == name, ContentTemplate.active.is_(True))
            .order_by(ContentTemplate.version.desc())
            .limit(1)
        )
    except DB_ERRORS:  # templates table unreachable: callers fall back to the built-in template text
        log.warning("content template %s unavailable", name, exc_info=True)
        return None


def render_jinja(subject: str | None, body: str, values: dict[str, Any]) -> tuple[str, str]:
    env = jinja_env()
    return (env.from_string(subject).render(**values) if subject else ""), env.from_string(body).render(**values)


def render_template(db: Session, name: str, values: dict[str, Any]) -> tuple[str, str]:
    """An active content_templates row (Jinja2, sandboxed) wins; otherwise the templates.* settings with plain {field}
    substitution (fields are checked against an allow-list on save, so no attribute access)."""
    row = active_template(db, name)
    if row is not None:
        return render_jinja(row.subject, row.body, values)
    subj = get(db, f"templates.{name}.subject") or ""
    body = get(db, f"templates.{name}.body") or ""
    return subj.format(**values), body.format(**values)


def _validate_places(key: str, value: Any) -> None:
    if value is None:
        return
    if key == "places.geo_points":
        for p in value:
            if not isinstance(p, dict) or not {"code", "name", "kind", "lat", "lon", "aliases"} <= set(p):
                raise ConfigError("Each place needs code, name, kind, lat, lon and aliases.")
            if p["kind"] not in ("chokepoint", "port", "city") or not -90 <= p["lat"] <= 90 or not -180 <= p["lon"] <= 180 or not p["aliases"]:
                raise ConfigError(f"Place {p.get('code')}: kind must be chokepoint/port/city, coordinates in range, at least one alias.")
    if key == "places.lanes":
        for l in value:
            if not isinstance(l, dict) or not {"code", "legs", "base_transit_days"} <= set(l) or len(l["legs"]) < 2 or not l["base_transit_days"] > 0:
                raise ConfigError(f"Lane {l.get('code') if isinstance(l, dict) else l}: needs code, at least 2 legs and transit days > 0.")


DEFAULTS = {k: s.default for k, s in REGISTRY.items()}
_cache: dict[str, tuple[float, Any]] = {}
TTL_SECONDS = 5.0  # other processes (MCP server, workers) see a console change within 5 s (spec 22.4)


class ConfigError(ValueError):
    pass


def _validate_colours(value: dict[str, Any]) -> None:
    """Exactly the three parts, each #rrggbb: the values are written into a stylesheet every visitor loads."""
    if set(value) != set(PALETTE_PARTS):
        raise ConfigError(f"Custom colours need exactly: {', '.join(PALETTE_PARTS)}.")
    bad = [k for k in PALETTE_PARTS if not (isinstance(value[k], str) and _HEX_COLOUR.fullmatch(value[k]))]
    if bad:
        raise ConfigError(f"Use a colour like #1e40af for: {', '.join(bad)}.")


def validate(key: str, value: Any) -> Any:
    s = REGISTRY.get(key)
    if s is None:
        raise ConfigError(f"Unknown setting '{key}'.")
    if s.type == "bool" and not isinstance(value, bool):
        raise ConfigError(f"'{key}' must be true or false.")
    if s.type in ("int", "float"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or (s.type == "int" and int(value) != value):
            raise ConfigError(f"'{key}' must be a{'n integer' if s.type == 'int' else ' number'}.")
        if (s.min is not None and value < s.min) or (s.max is not None and value > s.max):
            raise ConfigError(f"'{key}' must be between {s.min:g} and {s.max:g}.")
    if s.type == "enum" and value not in (s.options or []):
        raise ConfigError(f"'{key}' must be one of: {', '.join(s.options or [])}.")
    if s.type in ("str", "text") and not isinstance(value, str):
        raise ConfigError(f"'{key}' must be text.")
    if key.startswith("places."):
        _validate_places(key, value)
        return value
    if s.type == "list" and not isinstance(value, list):
        raise ConfigError(f"'{key}' must be a list.")
    if key == "watch.extra_rss_feeds" and not all(isinstance(u, str) and u.startswith("https://") for u in value):
        raise ConfigError("Each feed must be an https:// URL.")
    if key == "watch.keywords" and value is not None and not all(isinstance(k, str) and k.strip() for k in value):
        raise ConfigError("Keywords must be non-empty words.")
    if s.type == "dict" and not isinstance(value, dict):
        raise ConfigError(f"'{key}' must be an object.")
    if key == "ui.custom_colors":
        _validate_colours(value)
    if key == "ai.credit_since" and value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ConfigError("Use a date like 2026-12-08.")
    if key == "ai.prompt_versions":
        from app.llm import registry

        for name, ver in value.items():
            if not registry.selectable(name, str(ver)):
                raise ConfigError(f"Prompt {name} v{ver} does not exist or has not passed its golden tests.")
    if key in TEMPLATE_VARS:
        import string

        used = {f for _, f, _, _ in string.Formatter().parse(value) if f}
        bad = used - TEMPLATE_VARS[key]
        if bad:
            raise ConfigError(f"Unknown template variable(s): {', '.join(sorted(bad))}.")
    if key == "confidence.review" and value > get(None, "confidence.auto"):
        raise ConfigError("The medium band cannot start above the high band.")
    return value


def env_value(name: str) -> str | None:
    """A variable from the process environment, else from the .env file read by Settings.

    pydantic-settings loads .env into Settings without exporting it to os.environ, so os.getenv alone
    misses values a local (non-Docker) run sets only in .env. Only fields actually set by the environment
    or .env count; code defaults do not."""
    v = os.getenv(name)
    if v:
        return v
    try:
        from app.config import get_settings

        st = get_settings()
    except (ValueError, RuntimeError):  # pydantic ValidationError / ConfigError: an invalid .env is reported at startup
        return None
    field_name = name.lower()
    if field_name not in st.model_fields_set:
        return None
    v = getattr(st, field_name, None)
    return str(v) if v not in (None, "") else None


def is_locked(key: str) -> bool:
    """Kept for the console API: nothing is locked any more; the environment only supplies a default."""
    return False


_MISSING, _UNREADABLE = object(), object()


def _stored(db: Session | None, key: str) -> Any:
    """The console value for `key`; _MISSING when none is saved; _UNREADABLE when the database cannot be read.
    Without a session it opens its own, so background code (the AI router, schedulers) sees console changes at once."""
    if db is not None:
        row = db.get(ConfigEntry, key)
        return row.value if row is not None else _MISSING
    try:
        from sqlalchemy.orm import sessionmaker

        from app.db import get_engine

        with sessionmaker(get_engine())() as own:
            row = own.get(ConfigEntry, key)
            return row.value if row is not None else _MISSING
    except DB_ERRORS:
        log.warning("config %s: database unreadable; using the environment or default", key, exc_info=True)
        return _UNREADABLE


def _fallback(s: Setting | None, key: str) -> Any:
    env = env_value(s.locked_env) if s and s.locked_env else None
    return env if env else DEFAULTS.get(key)


def get(db: Session | None, key: str) -> Any:  # config values are JSON: str, number, bool, list or dict
    """Console value, else environment, else default. Only the database read is cached (5 s), so the environment
    fallback is always current."""
    import time

    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL_SECONDS:
        stored = hit[1]
    else:
        stored = _stored(db, key)
        if stored is _UNREADABLE:
            stored = hit[1] if hit else _MISSING
        else:
            _cache[key] = (time.monotonic(), stored)
    return _fallback(REGISTRY.get(key), key) if stored is _MISSING else stored


def set_value(db: Session, key: str, value: Any, actor: str, reason: str | None = None, ip: str | None = None) -> AuditLog:
    validate(key, value)
    before = get(db, key)
    row = db.get(ConfigEntry, key)
    if row is None:
        row = ConfigEntry(key=key)
        db.add(row)
    row.value, row.updated_by, row.updated_at = value, actor, now()
    from sqlalchemy import func, select

    version = (db.scalar(select(func.max(ConfigHistory.version)).where(ConfigHistory.key == key)) or 0) + 1
    db.add(ConfigHistory(key=key, version=version, old_value=before, new_value=value, changed_by_name=actor, ip=ip, reason=reason))
    log = AuditLog(
        actor=actor, action="config.set", target=key, before=before, after={"value": value, "reason": reason, "ip": ip} if (reason or ip) else value
    )
    db.add(log)
    db.flush()
    _cache.pop(key, None)  # CONFIG_CHANGED: reload in this process
    from app.conductor import events

    events.publish("config.changed", {"keys": [key]})
    return log


def audit_value(log: AuditLog) -> Any:
    a = log.after
    return a["value"] if isinstance(a, dict) and "value" in a and set(a) <= {"value", "reason", "ip"} else a


def reset_cache() -> None:
    _cache.clear()


def agent_mode(db: Session | None, code: str) -> str:
    return str(get(db, f"agents.{code}.mode"))


def public(db: Session) -> dict[str, Any]:
    from app.config import get_settings

    from app.llm.activities import truthy

    out = {k: truthy(get(db, k)) if s.type == "bool" else get(db, k) for k, s in REGISTRY.items() if s.public}
    out["auth.min_password_length"] = get_settings().auth_min_password_length   # the sign-up form states the real rule
    return out
