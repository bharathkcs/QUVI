"""MCP server (spec 14.1, UJ-14): one tool per agent, same service layer as REST, every tool
returns the Section 8.1 envelope. A disabled agent's tool returns status "disabled" (AC-AD-03).

Run:  python -m app.mcp_server            (stdio, for local clients)
      python -m app.mcp_server --http     (streamable HTTP on :8765/mcp, bearer MCP_AUTH_TOKEN)

W1 scoping: every call acts as MCP_USER_EMAIL (the service token is tied to that user). With AUTH_REQUIRED=true a tool
only reaches projects that user is a member of, and a viewer cannot use the write tool (create_bid_invites)."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

try:                                       # mcp >= 2: FastMCP was renamed MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                        # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef,attr-defined]  # mcp 1.x only; mypy sees 2.x
    from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]  # same 1.x fallback
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import sessionmaker

from app import runtime_config, services
from app.conductor import workflow
from app.auth import roles
from app.config import get_settings
from app.db import get_engine, init_db
from app.models import Bid, Document, Invite, Item, Package, PassportEvent, Project, User, WatchEventRow
from app.rag.ask import ask as ask_service

mcp = _Server("quvi")
# Tools returning an envelope dict use structured_output=False: the reply stays the JSON text content with no output
# schema, exactly as when they were annotated with a bare `dict` (typed `dict[str, Any]` would switch on structured output).
Session = sessionmaker(get_engine(), expire_on_commit=False)


def _disabled(code: str, subject: str) -> dict[str, Any]:
    return {"agent": code, "agent_version": "-", "run_id": None, "subject": {"code": subject}, "status": "disabled",
            "summary": f"{runtime_config.AGENTS[code]} is switched off by the administrator.", "result": {}, "confidence": 0.0,
            "confidence_band": "low", "handoff_reason": "Agent disabled", "sources": [], "warnings": [], "run_meta": {}}


def _gate(db: DbSession, code: str, subject: str) -> dict[str, Any] | None:
    return _disabled(code, subject) if runtime_config.agent_mode(db, code) in ("disabled", "paused") else None


MCP_USER_MISSING = "MCP_USER_EMAIL is not set: the MCP server must act as a named user (W1). Set it next to MCP_AUTH_TOKEN."


def _mcp_user(db: DbSession) -> User:
    """The user every tool call acts as (MCP_USER_EMAIL). Fails closed when unset or unknown."""
    email = get_settings().mcp_user_email.strip().lower()
    if not email:
        raise ToolError(MCP_USER_MISSING)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or user.status != "active":
        raise ToolError(f"MCP user {email} is not an active account.")
    return user


def _project(db: DbSession, project_id: str, write: bool = False) -> Project:
    """W1 scoping: with AUTH_REQUIRED=true the MCP user must be a member of the project (viewers read only)."""
    p = db.get(Project, project_id)
    if p is not None and get_settings().auth_required:
        role = roles.project_role(db, _mcp_user(db), p)
        if role is None:
            p = None
        elif write and role == roles.VIEWER:
            raise ToolError(roles.VIEW_ONLY_MESSAGE)
    elif p is None and get_settings().auth_required:
        _mcp_user(db)                                     # same "not configured" error whether or not the id exists
    if p is None:
        raise ToolError(f"Project {project_id} not found")
    return p


def _pkg(db: DbSession, p: Project, code: str) -> Package:
    k = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == code))
    if k is None:
        raise ValueError(f"Package {code} not found")
    return k


def _item(db: DbSession, p: Project, code: str) -> Item:
    i = db.scalar(select(Item).where(Item.project_id == p.id, Item.code == code))
    if i is None:
        raise ValueError(f"Item {code} not found")
    return i


@mcp.tool()
def list_packages(project_id: str) -> list[dict[str, Any]]:
    """Packages with status and deadlines."""
    with Session() as db:
        p = _project(db, project_id)
        return [{"code": k.code, "rfq_ref": k.rfq_ref, "title": k.title, "status": k.status,
                 "deadline": k.deadline.isoformat() if k.deadline else None} for k in db.scalars(select(Package).where(Package.project_id == p.id))]


@mcp.tool(structured_output=False)
def list_bids(project_id: str, package_code: str) -> dict[str, Any]:
    """A1 output: bids received and vendors not yet submitted. Sealed bids show only who and when."""
    with Session() as db:
        if (g := _gate(db, "A1", package_code)):
            return g
        p = _project(db, project_id)
        k = _pkg(db, p, package_code)
        bids = [{"vendor": b.vendor_name, "source": b.source, "version": b.version, "status": b.status, "received_at": b.received_at.isoformat()}
                for b in db.scalars(select(Bid).where(Bid.package_id == k.id))]
        done = {b["vendor"] for b in bids}
        return {
            "package_code": k.code,
            "deadline": k.deadline.isoformat() if k.deadline else None,
            "bids": bids,
            "not_yet_submitted": [i.vendor_name for i in db.scalars(select(Invite).where(Invite.package_id == k.id)) if i.vendor_name not in done],
        }


MAX_INVITE_VENDORS = 50


def _validate_invites(vendors: list[Any], deadline: str) -> tuple[datetime, list[dict[str, Any]]]:
    if not isinstance(vendors, list) or not vendors or len(vendors) > MAX_INVITE_VENDORS:
        raise ToolError(f"Give between 1 and {MAX_INVITE_VENDORS} vendors (too many or none).")
    if any(not isinstance(v, dict) or not v.get("name") or "@" not in str(v.get("email", "")) for v in vendors):
        raise ToolError("Every vendor needs a name and an email address.")
    try:
        when = datetime.fromisoformat(deadline)
    except (TypeError, ValueError):
        raise ToolError("deadline must be an ISO 8601 date-time.") from None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if when <= datetime.now(timezone.utc):
        raise ToolError("The deadline must be in the future.")
    return when, [{"name": str(v["name"]).strip()[:200], "email": str(v["email"]).strip().lower()} for v in vendors]


@mcp.tool(structured_output=False)
def create_bid_invites(project_id: str, package_code: str, vendors: list[dict[str, Any]], deadline: str, confirm: bool = False) -> dict[str, Any]:
    """Draft bid invites. Nothing is created or sent unless `confirm` is true, and even then invites are only created
    (never emailed): sending needs the package page in the UI. vendors = [{name, email}], deadline ISO 8601."""
    from app.agents.a1_intake.tokens import new_token

    with Session() as db:
        p = _project(db, project_id, write=True)  # access check first, for the preview as for the write
        _pkg(db, p, package_code)  # a bad package code fails at preview time
    when, preview = _validate_invites(vendors, deadline)
    if not confirm:
        return {
            "created": False,
            "sent": False,
            "requires_confirmation": True,
            "would_invite": preview,
            "deadline": when.isoformat(),
            "note": "Nothing was created. Call again with confirm=true to create the invites; they are sent from the package page.",
        }
    with Session() as db:
        p = _project(db, project_id, write=True)
        k = _pkg(db, p, package_code)
        k.deadline, k.status = when, "open"
        ids = []
        for v in preview:
            _, h = new_token()
            inv = Invite(package_id=k.id, vendor_name=v["name"], email=v["email"], token_hash=h, expires_at=k.deadline)
            db.add(inv)
            db.flush()
            ids.append(inv.id)
        db.commit()
        return {"created": True, "invite_ids": ids, "sent": False, "note": "Invites created, NOT sent. Send them from the package page."}


def _latest(db: DbSession, p: Project, prefix: str, key: str) -> dict[str, Any] | None:
    r = workflow.latest_run(db, p.id, prefix, key)
    return r.envelope if r else None


@mcp.tool(structured_output=False)
def assess_vendor(project_id: str, vendor_name: str) -> dict[str, Any] | None:
    """A2 output for a bidder (runs the checks if none exist)."""
    with Session() as db:
        if g := _gate(db, "A2", vendor_name):
            return g
        p = _project(db, project_id)
        env = _latest(db, p, "A2", f"vendor:{vendor_name}")
        if env is None:
            bid = db.scalar(
                select(Bid)
                .join(Package, Bid.package_id == Package.id)
                .where(Package.project_id == p.id, Bid.vendor_name == vendor_name, Bid.status == "open")
            )
            if bid is None:
                raise ValueError("No opened bid for this vendor")
            pkg = db.get(Package, bid.package_id)
            if pkg is None:
                raise ValueError("The bid's package no longer exists")
            workflow.run_a2_for_package(db, p, pkg, [bid], trigger="user")
            db.commit()
            env = _latest(db, p, "A2", f"vendor:{vendor_name}")
        return env


@mcp.tool(structured_output=False)
def level_bids(project_id: str, package_code: str) -> dict[str, Any]:
    """A3 output: leveled comparison and recommendation (the award stays a human decision)."""
    with Session() as db:
        if g := _gate(db, "A3", package_code):
            return g
        p = _project(db, project_id)
        k = _pkg(db, p, package_code)
        env = _latest(db, p, "A3", f"package:{k.code}")
        if env is None:
            if k.unsealed_at is None:
                raise ValueError("Bids are sealed until the deadline")
            r = workflow.run_a3(db, p, k, trigger="user")
            db.commit()
            env = r.envelope if r else None
        return env or {"status": "insufficient_data", "summary": "At least two opened bids are needed."}


@mcp.tool(structured_output=False)
def check_submittal(project_id: str, spec_document_id: str, submittal_document_id: str, item_code: str) -> dict[str, Any] | None:
    """A4 output: requirement-by-requirement verdicts decided by the rules engine."""
    with Session() as db:
        if g := _gate(db, "A4", item_code):
            return g
        p = _project(db, project_id)
        spec, sub = db.get(Document, spec_document_id), db.get(Document, submittal_document_id)
        if not spec or not sub or spec.project_id != p.id or sub.project_id != p.id:
            raise ValueError("Documents not found in this project")
        r = workflow.on_submittal_received(db, p, _item(db, p, item_code), spec, sub, trigger="user")
        db.commit()
        if r is None:
            raise ToolError("The submittal check did not produce a result.")
        return r.envelope


@mcp.tool(structured_output=False)
def predict_lead_time(project_id: str, item_code: str) -> dict[str, Any]:
    """A5 output: P10/P50/P90 weeks and dates with the method used (never a single date)."""
    with Session() as db:
        if g := _gate(db, "A5", item_code):
            return g
        p = _project(db, project_id)
        env = _latest(db, p, "A5", f"item:{item_code}")
        if env is None:
            r = workflow.on_lead_time_needed(db, p, _item(db, p, item_code), trigger="user")
            db.commit()
            env = r.envelope if r else {"status": "insufficient_data", "summary": "Set the item's category and vendor quote."}
        return env if env is not None else {"status": "insufficient_data"}


@mcp.tool()
def get_watch_events(project_id: str, min_severity: int = 0, since: str | None = None, location: str | None = None) -> list[dict[str, Any]]:
    """A6 events stored in the system (with source URLs and times)."""
    with Session() as db:
        if g := _gate(db, "A6", "watch"):
            return [g]
        _project(db, project_id)
        q = select(WatchEventRow).where(WatchEventRow.severity_final >= min_severity)
        if since:
            q = q.where(WatchEventRow.created_at >= datetime.fromisoformat(since))
        if location:
            q = q.where(WatchEventRow.location == location)
        return [r.data for r in db.scalars(q)]


@mcp.tool()
def get_route_alerts(project_id: str, item_code: str) -> list[dict[str, Any]]:
    """A6 events affecting the item's route."""
    return [e for e in get_watch_events(project_id) if item_code in e.get("affected_items", [])]


@mcp.tool(structured_output=False)
def assess_delivery_risk(project_id: str, item_code: str, what_if: dict[str, Any] | None = None) -> dict[str, Any]:
    """A7 output: chance of missing required-on-site, drivers, actions. Optional what_if overrides
    (review_mode, expedite_pct, ship_mode, sea_base_days, avoid_locations)."""
    with Session() as db:
        if g := _gate(db, "A7", item_code):
            return g
        p = _project(db, project_id)
        it = _item(db, p, item_code)
        if what_if:
            scenario = workflow.on_risk_needed(db, p, it, what_if=what_if, trigger="user")
            return dict(json.loads(scenario.model_dump_json())) if scenario else {"status": "insufficient_data"}
        env = _latest(db, p, "A7", f"item:{item_code}")
        if env is None:
            e = workflow.on_risk_needed(db, p, it, trigger="user")
            db.commit()
            missing = {"status": "insufficient_data", "summary": "Lead time or required-on-site date missing."}
            env = dict(json.loads(e.model_dump_json())) if e else missing
        return env


@mcp.tool(structured_output=False)
def find_alternatives(project_id: str, item_code: str, search_web: bool = False) -> dict[str, Any]:
    """A8 output: products from the datasheet library, each with a requirement match table. `search_web=true` also
    fetches manufacturer datasheets from the web (only if the server runs with ALTERNATIVES_WEB_SEARCH=on); every
    product is cited by its datasheet, with the requirements it meets or misses."""
    with Session() as db:
        if g := _gate(db, "A8", item_code):
            return g
        p = _project(db, project_id)
        env = None if search_web else _latest(db, p, "A8", f"item:{item_code}")
        if env is None:
            r = workflow.on_alternatives_needed(db, p, _item(db, p, item_code), trigger="user", search_web=search_web)
            db.commit()
            env = r.envelope if r else {"status": "insufficient_data", "summary": "The item's package has no spec."}
        return env if env is not None else {"status": "insufficient_data"}


@mcp.tool()
def get_item_passport(project_id: str, item_code: str) -> list[dict[str, Any]]:
    """Ordered passport events for an item."""
    with Session() as db:
        p = _project(db, project_id)
        it = _item(db, p, item_code)
        evs = list(
            db.scalars(
                select(PassportEvent).where(
                    PassportEvent.project_id == p.id,
                    (PassportEvent.item_id == it.id) | ((PassportEvent.package_id == it.package_id) & PassportEvent.item_id.is_(None)),
                )
            )
        )
        evs.sort(key=lambda e: e.created_at)
        return [{"at": e.created_at.isoformat(), "agent": e.agent, "event": e.event_type, "summary": e.summary} for e in evs]


@mcp.tool(structured_output=False)
def latest_safe_po_date(project_id: str, item_code: str) -> dict[str, Any]:
    """A7-01: the latest date a PO can be placed and still arrive by the need-by date (P80), from the latest A7 run.
    Read-only."""
    with Session() as db:
        if g := _gate(db, "A7", item_code):
            return g
        p = _project(db, project_id)
        it = _item(db, p, item_code)
        env = _latest(db, p, "A7", f"item:{item_code}")
        if env is None:
            e = workflow.on_risk_needed(db, p, it, trigger="user")
            db.commit()
            env = json.loads(e.model_dump_json()) if e else None
        r = (env or {}).get("result") or {}
        return {
            "item_code": item_code,
            "latest_safe_po_date": r.get("latest_safe_po_date"),
            "place_po_text": r.get("place_po_text"),
            "po_overdue": r.get("po_overdue"),
            "flag": r.get("flag"),
            "po_to_site_p80_days": r.get("po_to_site_p80_days"),
            "expected_delay_beyond_float_days": r.get("expected_delay_beyond_float_days"),
            "status": (env or {}).get("status", "insufficient_data"),
        }


@mcp.tool(structured_output=False)
def explain_decision(project_id: str, package_code: str) -> dict[str, Any]:
    """X-03: who decided, on which inputs (hash), rules/model versions, and whether the facts changed since (STALE).
    Read-only: approving or awarding is never possible over MCP; a person does it in the UI."""
    from app.models import Decision
    from app.trust import decisions as records

    with Session() as db:
        p = _project(db, project_id)
        d = db.scalar(
            select(Decision)
            .where(Decision.project_id == p.id, Decision.decision_type == "award", Decision.subject["package_code"].as_string() == package_code)
            .order_by(Decision.created_at.desc())
            .limit(1)
        )
        if d is None:
            return {"package_code": package_code, "decision_type": "award", "status": "none", "stale": False, "records": []}
        stale = records.check_stale(db, d)
        db.commit()
        return {
            "package_code": package_code,
            "decision_id": d.id,
            "decision_type": d.decision_type,
            "status": d.status,
            "stale": stale,
            "recommended": (d.subject or {}).get("recommended"),
            "chosen": d.chosen,
            "decided_by": d.decided_by,
            "inputs_hash": d.inputs_hash,
            "rules_version": d.rules_version,
            "model_version": d.model_version,
            "records": records.records_of(db, d.id),
        }


@mcp.tool(structured_output=False)
def ask_why(project_id: str, question: str, scope: dict[str, Any] | None = None) -> dict[str, Any]:
    """Verified answer with citations, or an abstention. Chat cannot change data."""
    with Session() as db:
        if not runtime_config.get(db, "features.ask_why"):
            return {"status": "disabled", "summary": "Ask why is switched off."}
        return ask_service(services.project_index(db, _project(db, project_id)), question, scope)


# ---------------------------------------------------------------- stateless tools (TRACK03 Step 5): no project, no setup
def _stateless(code: str, subject: str, fn: Any, *args: Any) -> dict[str, Any]:
    """Run one stateless specialist. The administrator's on/off switch still applies; a bad input is a ToolError."""
    from app.agents import stateless  # noqa: F401  (imported here: keeps MCP start-up light)
    with Session() as db:
        if (off := _gate(db, code, subject)) is not None:
            return off
    try:
        out: dict[str, Any] = fn(*args)
    except ValueError as e:
        raise ToolError(str(e)[:400]) from e
    return out


@mcp.tool(structured_output=False)
def level_bids_from_documents(documents: list[dict[str, Any]], spec: dict[str, Any] | None = None, currency: str = "INR",
                              category: str = "switchgear") -> dict[str, Any]:
    """Level 2-10 bids passed as [{name, base64}] (+ optional spec): leveled totals, scope gaps, ranking, sources.
    No QUVI project needed. Schema: docs/schemas/level_bids_from_documents.*.json"""
    from app.agents import stateless
    return _stateless("A3", "documents", stateless.level_bids_from_documents, documents, spec, currency, category)


@mcp.tool(structured_output=False)
def check_submittal_from_documents(spec: dict[str, Any], datasheet: dict[str, Any], category: str = "switchgear") -> dict[str, Any]:
    """Check a vendor datasheet {name, base64} against a spec {name, base64}: comply / deviate / missing per clause."""
    from app.agents import stateless
    return _stateless("A4", "documents", stateless.check_submittal_from_documents, spec, datasheet, category)


@mcp.tool(structured_output=False)
def predict_lead_time_for(category: str, rating: str | None = None, region: str | None = None, quantity: int = 1,
                          vendor_quote_weeks: float | None = None) -> dict[str, Any]:
    """Lead time P10/P50/P90 around a vendor's quoted weeks. Without a quote: insufficient data, no number."""
    from app.agents import stateless
    return _stateless("A5", category, stateless.predict_lead_time_for, category, rating, region, quantity, vendor_quote_weeks)


@mcp.tool(structured_output=False)
def assess_vendor_by_name(name: str, country: str | None = None, registry_ids: dict[str, str] | None = None) -> dict[str, Any]:
    """Vendor trust on a company name (+ country, registry ids): registry, sanctions and red-flag checks with sources."""
    from app.agents import stateless
    return _stateless("A2", name, stateless.assess_vendor_by_name, name, country, registry_ids)


@mcp.tool(structured_output=False)
def extract_bid(document: dict[str, Any]) -> dict[str, Any]:
    """Read one bid {name, base64}: supplier, total, currency, delivery, validity, warranty, rating, scope; each value
    with its page and line, or null."""
    from app.agents import stateless
    return _stateless("A3", document.get("name", "document"), stateless.extract_bid, document)


@mcp.tool(structured_output=False)
def prequalify_vendor(name: str, country: str | None = None, registry_ids: dict[str, str] | None = None) -> dict[str, Any]:
    """Pre-qualification scorecard for a company: licensing, safety, financial, legal and references, each pass / flag /
    fail / not_checked with evidence, source and time; overall verdict, reasons and confidence. Mock data is labelled."""
    from app.agents import stateless
    env = _stateless("A2", name, stateless.assess_vendor_by_name, name, country, registry_ids)
    card: dict[str, Any] = dict((env.get("result") or {}).get("scorecard") or {})
    return {"vendor": name, **card, "status": env.get("status"), "run_id": env.get("run_id")} if card else env


@mcp.tool(structured_output=False)
def discover_vendors(category: str, rating: str | None = None, region: str | None = None,
                     certifications: list[str] | None = None, count: int = 10) -> dict[str, Any]:
    """Possible suppliers for a category (+ rating, region, certifications) from public sources, ranked, each with its
    source link; a company found in only one source is flagged. Off unless the server runs with VENDOR_DISCOVERY=on."""
    from app.agents import stateless
    return _stateless("A9", category, stateless.discover_vendors, category, rating, region, certifications, count)


def main() -> None:
    from app.config import validate_startup

    validate_startup()
    init_db()
    if get_settings().auth_required and not get_settings().mcp_user_email.strip():
        sys.exit(MCP_USER_MISSING)
    if "--http" in sys.argv:
        token = os.getenv("MCP_AUTH_TOKEN")
        if not token:
            sys.exit("Set MCP_AUTH_TOKEN before starting the HTTP transport.")
        import uvicorn
        from starlette.middleware.base import BaseHTTPMiddleware
        from starlette.responses import JSONResponse

        app = mcp.streamable_http_app()

        class Bearer(BaseHTTPMiddleware):
            async def dispatch(self, request: Any, call_next: Any) -> Any:
                import hmac

                if not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()):
                    return JSONResponse({"error": "unauthorized"}, status_code=401)
                return await call_next(request)

        app.add_middleware(Bearer)
        from app.security.limits import install_mcp

        install_mcp(app)  # W8: 120 req/min per client (outermost, so token guessing is throttled too)
        uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("MCP_PORT", "8765")))
    else:
        mcp.run()


if __name__ == "__main__":
    main()
