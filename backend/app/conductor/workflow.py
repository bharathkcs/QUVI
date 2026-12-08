"""Conductor (spec 8.3, 8.4): the event map and the agent handlers.

Each handler loads its inputs from the database, runs the agent, records an `agent_runs` row (with
idempotency key, models, tokens, cost and a node step log), writes the normalised output tables
(app/persist.py) and a passport stamp, and publishes an SSE event. Agent switches
(enabled/paused/manual/disabled) are checked before every automatic run and a skip is logged.

Orchestration: the public entry points (`on_bid_deadline_passed`, `on_submittal_received`,
`on_lead_time_needed`, `on_risk_needed`) start LangGraph graphs (app/conductor/graphs.py): a package graph
that pauses at `await_award` with `interrupt()` until `POST /decisions` resumes it, and an item graph
submittal -> lead time -> risk -> alternatives. Graphs are checkpointed (SQLite/Postgres), so a restart
resumes from the last completed node. Inside a graph the next step is a graph edge; the matching 8.4 event
is still written to the outbox (status done, `handled_by: graph ...`) as the audit trail. Outside a graph
(LangGraph unavailable, or a handler called directly) the transactional outbox drives the same chain."""
from __future__ import annotations

import dataclasses

import contextvars
import copy
import hashlib
import json
import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.agents.a2_vendor_trust.agent import VendorTrustAgent
from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.agents.a4_submittal.agent import SubmittalAgent
from app.agents.a5_lead_time.agent import LeadTimeAgent
from app.agents.a5_lead_time.delivery_history import history_for
from app.agents.a7_delivery_risk.agent import DeliveryRiskAgent, RiskInputs
from app.agents.a8_alternatives.agent import AlternativesAgent
from app.agents.base import Envelope
from app.conductor import events
from app.conductor.corrections import CORRECTABLE_ITEM_FIELDS as CORRECTABLE_ITEM_FIELDS
from app.conductor.corrections import LEAD_TIME_FIELDS as LEAD_TIME_FIELDS
from app.conductor.corrections import on_user_correction as on_user_correction
from app.conductor.corrections import stale_runs as stale_runs
from app.conductor.outbox import emit
from app.conductor.schedule import _local as _local
from app.conductor.schedule import _marker as _marker
from app.conductor.schedule import daily_tick as daily_tick
from app.conductor.schedule import get_settings_tz as get_settings_tz
from app.conductor.schedule import maybe_send_digests as maybe_send_digests
from app.conductor.schedule import purge_retention as purge_retention
from app.conductor.schedule import tick as tick
from app.conductor.schedule import weekly_digest as weekly_digest
from app.conductor.watch import SOURCE_HEALTH_KEY as SOURCE_HEALTH_KEY
from app.conductor.watch import on_watch_poll as on_watch_poll
from app.conductor.watch import record_source_health as record_source_health
from app.conductor.watch import safe_error as safe_error
from app.conductor.watch import source_health as source_health
from app.conductor.watch import watch_items as watch_items
from app.config import get_settings, load_yaml
from app.errors import DB_ERRORS
from app.models import (
    AgentRun,
    Bid,
    Decision,
    Document,
    Item,
    OutboxEvent,
    Package,
    PassportEvent,
    Project,
    User,
    Vendor,
    VendorCheck,
    WatchEventRow,
    now,
)

log = logging.getLogger("conductor")

# Execution context (set by the outbox dispatcher and by graph nodes)
CURRENT_EVENT: contextvars.ContextVar[str | None] = contextvars.ContextVar("pdesk_event", default=None)
IN_GRAPH: contextvars.ContextVar[str | None] = contextvars.ContextVar("pdesk_graph", default=None)       # thread id
CURRENT_NODE: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("pdesk_node", default=None)
NODE_RUNS: contextvars.ContextVar[list[Any] | None] = contextvars.ContextVar("pdesk_node_runs", default=None)


class _StepLog(list[Any]):
    """Recent conductor steps for the Activity log. Appends stay in memory as a cache; slicing reads the
    durable sources (agent_runs.steps + outbox_events), so the log survives restarts and is shared by
    every process. Falls back to the in-memory cache if the database cannot be read."""

    def __getitem__(self, idx: Any) -> Any:
        if isinstance(idx, slice):
            try:
                from sqlalchemy.orm import sessionmaker

                from app.db import get_engine
                with sessionmaker(get_engine())() as db:
                    return recent_steps(db, limit=500)[idx]
            except DB_ERRORS:  # documented fallback: the in-memory cache below
                log.warning("durable step log unavailable; showing the in-memory steps", exc_info=True)
        return list.__getitem__(self, idx)


STEP_LOG: _StepLog = _StepLog()


def _step(event: str, action: str, outcome: str, **kw: Any) -> None:
    STEP_LOG.append({"at": now().isoformat(timespec="seconds"), "event": event, "action": action, "outcome": outcome, **kw})
    del STEP_LOG[:-500]


def durable_step(db: Session, project: Project | None, node: str, outcome: str, start: datetime | None = None, **kw: Any) -> None:
    """A conductor step that produced no agent run (unseal, await_award, a skipped agent...): kept as a done
    outbox row (CONDUCTOR_STEP) so the Activity log is durable."""
    if project is None:
        return
    db.add(OutboxEvent(event="CONDUCTOR_STEP", project_id=project.id, status="done", processed_at=now(),
                       payload={"node": node, "outcome": outcome, "start": (start or now()).isoformat(timespec="milliseconds"),
                                "end": now().isoformat(timespec="milliseconds"), "thread": IN_GRAPH.get(), **kw}))
    db.flush()


def allowed(db: Session, code: str, automatic: bool = True, project: Project | None = None) -> bool:
    mode = runtime_config.agent_mode(db, code)
    if mode in ("paused", "disabled") or (automatic and mode == "manual"):
        _step("-", f"run {code}", f"skipped_{mode}")
        durable_step(db, project, f"run {code}", f"skipped_{mode}")
        return False
    return True


def chain(db: Session, event: str, project: Project, **payload: Any) -> None:
    """Emit the next 8.4 event. Inside a graph the graph's edge does the work, so the event is written as an
    already-handled audit row instead of being dispatched a second time."""
    if IN_GRAPH.get():
        db.add(OutboxEvent(event=event, project_id=project.id, status="done", processed_at=now(),
                           payload={**payload, "handled_by": f"graph {IN_GRAPH.get()}"}))
        db.flush()
        return
    emit(db, event, project, **payload)


def recent_steps(db: Session, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """Activity log: node steps of agent runs and the outbox events, oldest first."""
    q = select(AgentRun).where(AgentRun.steps.is_not(None))
    o = select(OutboxEvent)
    if project_id:
        q, o = q.where(AgentRun.project_id == project_id), o.where(OutboxEvent.project_id == project_id)
    out: list[dict[str, Any]] = []
    for r in db.scalars(q.order_by(AgentRun.started_at.desc()).limit(limit)):
        for st in r.steps or []:
            out.append({"at": st.get("start"), "event": st.get("node"), "action": f"{r.agent} {r.subject_key or ''}".strip(),
                        "outcome": st.get("outcome"), "run_id": r.id, "end": st.get("end"), "thread": st.get("thread")})
    for e in db.scalars(o.order_by(OutboxEvent.created_at.desc()).limit(limit)):
        pl = e.payload or {}
        if e.event == "CONDUCTOR_STEP":
            out.append({"at": pl.get("start"), "event": pl.get("node"), "action": pl.get("thread") or "conductor",
                        "outcome": pl.get("outcome"), "end": pl.get("end")})
        else:
            at = e.created_at.isoformat(timespec="milliseconds") if e.created_at else None
            out.append({"at": at, "event": e.event, "action": pl.get("handled_by") or "dispatch", "outcome": e.status,
                        "event_id": e.id, "attempts": e.attempts})
    out.sort(key=lambda x: str(x.get("at") or ""))
    return out[-limit:]


def latest_run(db: Session, project_id: str, agent_prefix: str, subject_key: str) -> AgentRun | None:
    return db.scalar(select(AgentRun).where(AgentRun.project_id == project_id, AgentRun.subject_key == subject_key,
                                            AgentRun.agent.like(f"{agent_prefix}%")).order_by(AgentRun.started_at.desc()).limit(1))


def latest_runs(db: Session, project_id: str, agent_prefix: str, subject_keys: list[str]) -> dict[str, AgentRun]:
    """`latest_run` for many subjects in one query (W13: list screens called it once per item, an N+1). Same rule:
    per subject, the run with the newest `started_at` among agents starting with `agent_prefix`."""
    if not subject_keys:
        return {}
    newest = func.row_number().over(partition_by=AgentRun.subject_key, order_by=AgentRun.started_at.desc()).label("rn")
    ranked = (select(AgentRun.id, newest)
              .where(AgentRun.project_id == project_id, AgentRun.subject_key.in_(subject_keys),
                     AgentRun.agent.like(f"{agent_prefix}%"))
              .subquery())
    rows = db.scalars(select(AgentRun).join(ranked, AgentRun.id == ranked.c.id).where(ranked.c.rn == 1))
    return {r.subject_key: r for r in rows if r.subject_key is not None}


def idempotency_key(agent: str, subject_key: str) -> str | None:
    """Event id + agent (+ subject, since one event can run an agent for several bidders)."""
    ev = CURRENT_EVENT.get()
    if not ev:
        return None
    return f"{ev}:{agent[:2]}:{hashlib.sha256(subject_key.encode()).hexdigest()[:16]}"


def attach_db_document_ids(db: Session, project: Project, env: Envelope) -> None:
    """Evidence sources name documents by content hash prefix; add the stored document's id (`db_document_id`) so the
    UI can open the exact page and box."""
    cache: dict[str, str | None] = {}
    for src in env.sources:
        prefix = src.get("document_id") if isinstance(src, dict) else None
        if not prefix or src.get("type") != "document":
            continue
        if prefix not in cache:
            cache[prefix] = db.scalar(select(Document.id).where(Document.project_id == project.id,
                                                                 Document.sha256.like(f"{prefix}%")).limit(1))
        if cache[prefix]:
            src["db_document_id"] = cache[prefix]


def record(db: Session, project: Project, env: Envelope, subject_key: str, event_type: str, trigger: str = "event",
           item: Item | None = None, package: Package | None = None, input_hash: str | None = None) -> AgentRun:
    key = idempotency_key(env.agent, subject_key)
    if key:
        dup = db.scalar(select(AgentRun).where(AgentRun.idempotency_key == key))
        if dup is not None:                               # a re-delivered event never creates a second run (NFR-03)
            _step(event_type, f"{env.agent} {subject_key}", "duplicate_skipped")
            return dup
    attach_db_document_ids(db, project, env)
    meta = env.run_meta
    node = CURRENT_NODE.get()
    started = now() - timedelta(milliseconds=meta.latency_ms or 0)
    step = {"node": node["node"] if node else f"run {env.agent[:2]}", "thread": node.get("thread") if node else None,
            "start": (node["start"] if node else started).isoformat(timespec="milliseconds"),
            "end": now().isoformat(timespec="milliseconds"), "outcome": env.status}
    run = AgentRun(id=env.run_id, project_id=project.id, subject_key=subject_key, agent=env.agent, trigger=trigger,
                   trigger_ref=CURRENT_EVENT.get() or IN_GRAPH.get(), status=env.status, input_hash=input_hash, idempotency_key=key,
                   envelope=json.loads(env.model_dump_json()), models=list(meta.models or []) or ["rules"], tokens_in=meta.tokens_in,
                   tokens_out=meta.tokens_out, cost_usd=meta.cost_usd, latency_ms=meta.latency_ms, steps=[step],
                   error=(env.handoff_reason or env.summary) if env.status == "failed" else None, started_at=started, ended_at=now(),
                   world_version=(env.result or {}).get("world_version") if isinstance(env.result, dict) else None)   # A6-07
    db.add(run)
    db.flush()
    runs = NODE_RUNS.get()
    if runs is not None:
        runs.append(run)
    from app.persist import persist_envelope
    persist_envelope(db, project, env, run, item=item, package=package)
    db.add(PassportEvent(project_id=project.id, item_id=item.id if item else None, package_id=package.id if package else None,
                         agent=env.agent[:2], event_type=event_type, summary=env.summary, confidence=env.confidence,
                         status=env.status, run_id=run.id))
    db.flush()
    events.publish("run.finished", {"project_id": project.id, "agent": env.agent, "status": env.status, "run_id": env.run_id,
                                    "subject": subject_key, "summary": env.summary, "at": now().isoformat(timespec="seconds")})
    return run


def _parsed(doc: Document) -> Any:
    from app.services import load_parsed
    return load_parsed(doc)


# --------------------------------------------------------------------------- package flow
def open_bids(db: Session, pkg: Package) -> list[Bid]:
    """Latest open version per vendor."""
    bids = list(db.scalars(select(Bid).where(Bid.package_id == pkg.id, Bid.status == "open").order_by(Bid.version)))
    latest: dict[str, Bid] = {}
    for b in bids:
        latest[b.vendor_name] = b
    return list(latest.values())


# Step 1 (background jobs): a job sets this so the long steps below can say what they are doing ("Comparing bids").
PROGRESS: contextvars.ContextVar[Any] = contextvars.ContextVar("pdesk_job_progress", default=None)


def report(step: str, frac: float) -> None:
    cb = PROGRESS.get()
    if cb is not None:
        cb(step, frac)


def on_bid_deadline_passed(db: Session, project: Project, pkg: Package, actor: str = "beat") -> None:
    """BID_DEADLINE_PASSED: unseal; A2 for all bidders, then A3; pause for the award decision (package graph)."""
    if not IN_GRAPH.get():
        from app.conductor import graphs
        if graphs.run_package(db, project, pkg, actor) is not None:
            return
    unseal(db, project, pkg, actor)
    bids = open_bids(db, pkg)
    labels = run_a2_for_package(db, project, pkg, bids)
    run_a3(db, project, pkg, labels)


def unseal(db: Session, project: Project, pkg: Package, actor: str = "beat") -> None:
    for b in db.scalars(select(Bid).where(Bid.package_id == pkg.id, Bid.status == "sealed")):
        b.status = "open"
    pkg.unsealed_at = pkg.unsealed_at or now()
    pkg.status = "closed"
    db.flush()
    _step("BID_DEADLINE_PASSED", f"unseal {pkg.code}", "done", by=actor)


def _bid_docs(db: Session, bid: Bid) -> list[Document]:
    return [d for d in (db.get(Document, i) for i in (bid.document_ids or [])) if d is not None and d.mime == "application/pdf"]


def run_a2_for_package(db: Session, project: Project, pkg: Package, bids: list[Bid], trigger: str = "event") -> dict[str, str]:
    labels: dict[str, str] = {}
    if not allowed(db, "A2", trigger != "user", project):
        return labels                                   # A3 continues; vendors shown as "not checked"
    report("Checking suppliers", 0.2)
    parsed = {b.vendor_name: [_parsed(d) for d in _bid_docs(db, b)] for b in bids}
    totals = {}
    for b in bids:                                      # quoted totals for the price-sanity check
        if b.form and b.form.get("total_price"):
            totals[b.vendor_name] = float(b.form["total_price"])
    if len(totals) < len(bids):
        pre = BidLevelingAgent().run([d for ds in parsed.values() for d in ds[:1]], package_code=pkg.code)
        for v in pre.result["vendors"]:
            totals.setdefault(v["vendor"], v["quoted_total"])
    from app.agents.a2_vendor_trust.trust import latest_a3_results
    a3_prev = latest_a3_results(db, project.id)                 # A2-06: collusion signals from the last A3 runs
    for b in bids:
        env = VendorTrustAgent().run(b.vendor_name, parsed[b.vendor_name], form=(b.form or {}).get("identity"),
                                     quoted_total=totals.get(b.vendor_name), peer_totals=list(totals.values()),
                                     a3_results=a3_prev, vendor_history=history_for(db, b.vendor_name, project_id=project.id))
        v = save_vendor(db, project, env)
        record(db, project, env, f"vendor:{b.vendor_name}", "vendor_assessed", trigger, package=pkg)
        _save_contacts(db, v, b)
        labels[b.vendor_name] = env.result["label"]
    _step("VENDOR_ASSESSED", f"A2 x{len(bids)} for {pkg.code}", "done")
    return labels


def _save_contacts(db: Session, vendor: Vendor, bid: Bid) -> None:
    """vendor_contacts from the bid form (contact person, phone) and the invite e-mail (UJ-03, UJ-04)."""
    from app.models import Invite
    from app.persist import add_vendor_contact
    inv = db.get(Invite, bid.invite_id) if bid.invite_id else None
    form = bid.form or {}
    add_vendor_contact(db, vendor, form.get("contact_person"), inv.email if inv else form.get("email"), form.get("phone"))
    if inv is not None and not vendor.email:
        vendor.email = inv.email
    db.flush()


def save_vendor(db: Session, project: Project, env: Envelope) -> Vendor:
    r = env.result
    v = db.scalar(select(Vendor).where(Vendor.project_id == project.id, Vendor.name == r["vendor"]))
    if v is None:
        v = Vendor(project_id=project.id, name=r["vendor"])
        db.add(v)
        db.flush()
    v.label, v.ml_risk_score, v.assessed_at, v.last_run_id = r["label"], r["ml_risk_score"], now(), env.run_id
    v.gstin = r["identity"].get("gstin") or v.gstin
    for old in db.scalars(select(VendorCheck).where(VendorCheck.vendor_id == v.id)):
        db.delete(old)
    for c in r["checks"]:
        db.add(VendorCheck(vendor_id=v.id, check_type=c["type"], result=c["result"], value=c["value"], evidence_text=c["evidence"],
                           source_name=c["source_name"], source_url=c["source_url"], checked_at=c["checked_at"], provider=c["provider"]))
    db.flush()
    return v


def run_a3(db: Session, project: Project, pkg: Package, labels: dict[str, str] | None = None, trigger: str = "event") -> AgentRun | None:
    if not allowed(db, "A3", trigger != "user", project):
        return None
    bids = open_bids(db, pkg)
    if len(bids) < 2:
        _step("LEVELING", pkg.code, "insufficient_bids")
        return None
    if labels is None:
        labels = {v.name: v.label for v in db.scalars(select(Vendor).where(Vendor.project_id == project.id)) if v.label}
    report("Comparing bids", 0.6)
    docs = [(d, b) for b in sorted(bids, key=lambda b: b.vendor_name) for d in _bid_docs(db, b)]
    spec = db.scalar(select(Document).where(Document.package_id == pkg.id, Document.kind == "spec"))
    floats = [i for i in db.scalars(select(Item.total_float_days).where(Item.package_id == pkg.id)) if i is not None]
    float_weeks = min(floats) / 7 if floats else None                      # BR-21 tie policy: does delivery matter?
    parsed = [dataclasses.replace(_parsed(d), vendor_hint=b.vendor_name) if b.source == "upload" else _parsed(d) for d, b in docs]
    env = BidLevelingAgent().run(parsed, spec=_parsed(spec) if spec else None, package_code=pkg.code,
                                 trust_labels=labels, category=pkg.category, currency=project.currency,
                                 critical_path=bool(floats) and min(floats) <= 0, float_weeks=float_weeks)
    run = record(db, project, env, f"package:{pkg.code}", "bids_leveled", trigger, package=pkg,
                 input_hash=hashlib.sha256("".join(sorted(d.sha256 for d, _ in docs)).encode()).hexdigest())
    pkg.status = "awaiting_award"
    if env.result.get("recommended") and not db.scalar(select(Decision).where(
            Decision.project_id == project.id, Decision.decision_type == "award", Decision.status == "pending",
            Decision.subject["package_code"].as_string() == pkg.code)):
        rec = env.result["recommended"]
        db.add(Decision(project_id=project.id, decision_type="award",
                        subject={"package_code": pkg.code, "recommended": rec["vendor"], "run_id": env.run_id,
                                 "summary": f"{pkg.code}: comparison ready. Recommended: {rec['vendor']}.",
                                 "high_risk_vendors": [n for n, l in (labels or {}).items() if l == "HIGH_RISK"]}))
        events.publish("decision.created", {"project_id": project.id, "subject": f"package:{pkg.code}",
                                            "summary": f"{pkg.code}: comparison ready. Recommended: {rec['vendor']}."})
    db.flush()
    _step("LEVELING_DONE", pkg.code, "award card created")
    return run


def ensure_fresh_vendor_checks(db: Session, project: Project, pkg: Package, vendor: str) -> bool:
    """BR-12: vendor checks older than agents.A2.recheck_days are re-run before an award decision."""
    v = db.scalar(select(Vendor).where(Vendor.project_id == project.id, Vendor.name == vendor))
    if v is None or v.assessed_at is None:
        return False
    days = int(runtime_config.get(db, "agents.A2.recheck_days") or 30)
    at = v.assessed_at if v.assessed_at.tzinfo else v.assessed_at.replace(tzinfo=timezone.utc)
    if now() - at <= timedelta(days=days):
        return False
    bid = db.scalar(select(Bid).where(Bid.vendor_name == v.name, Bid.package_id == pkg.id, Bid.status == "open")
                    .order_by(Bid.version.desc()).limit(1))
    if bid is None:
        return False
    run_a2_for_package(db, project, pkg, [bid], trigger="user")
    return True


def on_award_confirmed(db: Session, project: Project, pkg: Package, vendor: str, reason: str | None, user: User) -> None:
    pkg.awarded_vendor, pkg.award_reason, pkg.awarded_at, pkg.status = vendor, reason, now(), "awarded"
    from app.agents.a1_intake.messages import queue_order_confirmation
    queue_order_confirmation(db, pkg, vendor)            # A1-06: in the vendor's language, queued once via the outbox (X-05)
    for it in db.scalars(select(Item).where(Item.package_id == pkg.id)):
        it.vendor_name = vendor
        db.add(PassportEvent(project_id=project.id, item_id=it.id, package_id=pkg.id, agent="US", event_type="award_confirmed",
                             summary=f"Award confirmed to {vendor} by {user.name}" + (f": {reason}" if reason else ""),
                             confidence=1.0, status="ok"))
        db.flush()
        chain(db, "AWARD_CONFIRMED", project, item_id=it.id)


# --------------------------------------------------------------------------- item flow
def on_submittal_received(db: Session, project: Project, item: Item, spec: Document, sub: Document, trigger: str = "event") -> AgentRun | None:
    """SUBMITTAL_RECEIVED: A4, then (item graph) A5 -> A7 -> A8. Returns the A4 run."""
    if not IN_GRAPH.get():
        from app.conductor import graphs
        out = graphs.run_item(db, project, item, "submittal", trigger=trigger, spec_id=spec.id, sub_id=sub.id)
        if out is not None:
            return db.get(AgentRun, out["a4_run_id"]) if out.get("a4_run_id") else None
    if not allowed(db, "A4", trigger != "user", project):
        return None
    pkg = db.get(Package, item.package_id) if item.package_id else None
    from app.storage import storage as _storage
    try:                                              # A4-07: the PDF itself, so datasheet tables are read with find_tables
        sub_pdf = _storage().get(sub.storage_key) if sub.mime == "application/pdf" else None
    except (OSError, KeyError):
        sub_pdf = None
    env = SubmittalAgent().run(_parsed(spec), _parsed(sub), item_code=item.code, category=pkg.category if pkg else "switchgear",
                               submittal_pdf=sub_pdf)
    run = record(db, project, env, f"item:{item.code}", "submittal_reviewed", trigger, item=item, package=pkg,
                 input_hash=hashlib.sha256((spec.sha256 + sub.sha256).encode()).hexdigest())
    ov = env.result["overall"]
    item.submittal_state = {"APPROVED": "approved", "APPROVED_AS_NOTED": "approved", "REVISE_AND_RESUBMIT": "rejected"}.get(ov, "under_review")
    if item.submittal_state == "approved" and item.release_date is None:
        item.release_date = date.today()
    db.flush()
    chain(db, "SUBMITTAL_REVIEWED", project, item_id=item.id)         # -> A5 -> A7
    return run


def on_lead_time_needed(db: Session, project: Project, item: Item, trigger: str = "event", today: date | None = None) -> AgentRun | None:
    """A5, then (item graph) A7 -> A8. Returns the A5 run."""
    if not IN_GRAPH.get():
        from app.conductor import graphs
        out = graphs.run_item(db, project, item, "lead_time", trigger=trigger, today=today)
        if out is not None:
            return db.get(AgentRun, out["a5_run_id"]) if out.get("a5_run_id") else None
    if not item.category or not allowed(db, "A5", trigger != "user", project):
        return None
    a4 = latest_run(db, project.id, "A4", f"item:{item.code}")
    est = (a4.envelope or {})["result"].get("est_resubmittal_days_p50", 0) if a4 and item.submittal_state == "rejected" else 0
    env = LeadTimeAgent().run(item.code, item.category, item.rating_class, item.quoted_lead_time_weeks, item.manufacturer_region,
                              item.po_date, release_date=item.release_date if item.submittal_state == "approved" else None,
                              today=today, est_resubmittal_days=est, vendor=item.vendor_name,
                              vendor_history=history_for(db, item.vendor_name, before=today or date.today(),
                                                         project_id=project.id))
    run = record(db, project, env, f"item:{item.code}", "lead_time_updated", trigger, item=item)
    if env.status != "insufficient_data":
        chain(db, "LEAD_TIME_UPDATED", project, item_id=item.id, today=today.isoformat() if today else None)  # -> A7
    return run


def unresolved_watch_events(db: Session) -> list[WatchEventRow]:
    return list(db.scalars(select(WatchEventRow).where(WatchEventRow.status != "resolved")))


def active_events_for(db: Session, item: Item, events: list[WatchEventRow] | None = None) -> list[dict[str, Any]]:
    """Route events, events on the lane's alternative legs (A7-05 mixture: used only if the cargo diverts) and A6
    plant-city events mapped to the vendor's plant (`Item.origin_city`, A7-06), each tagged with its `kind`.
    `events`: the unresolved watch events, when the caller already loaded them for several items (W13)."""
    route = set(item.route or [])
    lane = next((ln for ln in load_yaml("lanes.yaml")["lanes"] if ln["code"] == item.lane_code), None) if item.lane_code else None
    alt = set((lane or {}).get("alternative", {}).get("legs", [])) - route
    plant = (item.origin_city or "").strip().lower()
    out = []
    for e in (events if events is not None else unresolved_watch_events(db)):
        if e.location in route:
            kind = "route"
        elif e.location in alt:
            kind = "route_alternative"
        elif plant and e.location.strip().lower() == plant:
            kind = "plant"
        else:
            continue
        d = e.data
        out.append({"id": e.group_id, "status": d["status"], "delay_low": d["expected_delay_days_low"],
                    "delay_high": d["expected_delay_days_high"], "location": e.location, "kind": kind, "category": e.category})
    return out


class _Unset:
    """Marks an argument the caller did not pass (None is a meaningful value: no run)."""


_UNSET = _Unset()


def risk_inputs(db: Session, project: Project, item: Item, today: date | None = None, *,
                a5: AgentRun | None | _Unset = _UNSET, events: list[WatchEventRow] | None = None) -> RiskInputs | None:
    """`a5` (the item's latest A5 run, None when there is none) and `events` let a caller that builds inputs for every
    item pass prefetched rows (W13); by default they are loaded here."""
    if isinstance(a5, _Unset):
        a5 = latest_run(db, project.id, "A5", f"item:{item.code}")
    if a5 is None or not a5.envelope or a5.envelope["status"] == "insufficient_data":
        return None
    r = a5.envelope["result"]
    lane = next((l for l in load_yaml("lanes.yaml")["lanes"] if l["code"] == item.lane_code), None)
    return RiskInputs(item_code=item.code, required_on_site=item.required_on_site, total_float_days=item.total_float_days,
                      lead_weeks={**r["weeks"], "method": r["method"]}, submittal_state=item.submittal_state,
                      release_date=item.release_date, ship_mode=item.ship_mode or "road", lane_code=item.lane_code,
                      sea_base_days=lane["base_transit_days"] if lane else None, is_import=item.is_import,
                      events=active_events_for(db, item, events), today=today, po_date=item.po_date,
                      quote_basis=r.get("quote_basis"), seasonal_transport_days=float(r.get("seasonal_transport_days") or 0.0),
                      shipped_eta=item.shipped_eta, eta_source=item.eta_source)


def _network_parts(db: Session, project: Project, today: date, n: int, simulate: bool = True) -> dict[str, Any]:
    """Shared by the critical-path API and A8: risk inputs, links, joint samples, plan days and nodes.
    simulate=False stops after the database part (inputs, links, install days); `_simulate_network` adds the rest."""
    from app.agents.a7_delivery_risk import network as net
    from app.models import ScheduleLink
    inputs, excluded = {}, []
    items = list(db.scalars(select(Item).where(Item.project_id == project.id).order_by(Item.code)))
    a5_runs = latest_runs(db, project.id, "A5", [f"item:{it.code}" for it in items])
    watch = unresolved_watch_events(db)
    for it in items:
        inp = risk_inputs(db, project, it, today, a5=a5_runs.get(f"item:{it.code}"), events=watch)
        if inp is None:
            excluded.append({"code": it.code, "reason": "no lead-time estimate yet (set the category and the vendor quote)"})
        else:
            inputs[it.code] = inp
    rows = list(db.scalars(select(ScheduleLink).where(ScheduleLink.project_id == project.id)))
    links = [net.Link(r.pred, r.succ, float(r.lag_days or 0)) for r in rows if r.pred in inputs and r.succ in inputs]
    dropped = [{"pred": r.pred, "succ": r.succ, "reason": "names an item without a lead-time estimate"}
               for r in rows if not (r.pred in inputs and r.succ in inputs)]
    out = {"inputs": inputs, "links": links, "excluded": excluded, "dropped": dropped, "samples": {}, "nodes": [],
           "install_days": {it.code: it.install_days for it in items if it.code in inputs}}
    if simulate:
        _simulate_network(out, today, n)
    return out


def _simulate_network(parts: dict[str, Any], today: date, n: int) -> None:
    """Joint Monte Carlo samples, plan days and CPM nodes for `parts` (in place). CPU only, no database."""
    import numpy as np

    from app.agents.a7_delivery_risk import network as net
    inputs = parts["inputs"]
    if not inputs:
        return
    samples = net.joint_samples(inputs, n=n, seed=get_settings().risk_random_seed, start=today)
    plan = {c: float((i.required_on_site - today).days) if i.required_on_site else float(np.percentile(samples[c], 50))
            for c, i in inputs.items()}
    default_days = float(load_yaml("risk.yaml")["joint"].get("default_install_days", 0))
    days = parts["install_days"]
    parts["samples"] = samples
    parts["nodes"] = [net.Node(c, plan[c], float(days[c]) if days.get(c) is not None else default_days) for c in inputs]


# W13: GET /critical-path re-ran the joint Monte Carlo on every request (the most CPU-heavy read under load). The result
# is a pure function of the inputs below, so it is memoised on their hash; any change (a new A5 run, an edited item, a
# watch event, a schedule link, config or settings, the date) gives a new key. Bounded; hits are returned as deep copies.
_NETWORK_CACHE: dict[str, dict[str, Any]] = {}
_NETWORK_CACHE_MAX = 256
_NETWORK_CACHE_LOCK = threading.Lock()


def _network_key(parts: dict[str, Any], today: date, n: int) -> str:
    from dataclasses import asdict
    blob = json.dumps({"inputs": {c: asdict(i) for c, i in parts["inputs"].items()},
                       "links": [[lk.pred, lk.succ, lk.lag_days] for lk in parts["links"]], "install": parts["install_days"],
                       "n": n, "today": today.isoformat(), "risk": load_yaml("risk.yaml"), "lanes": load_yaml("lanes.yaml"),
                       "settings": get_settings().model_dump()}, default=str, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _project_network_cached(parts: dict[str, Any], today: date, n: int) -> dict[str, Any]:
    from app.agents.a7_delivery_risk import network as net
    key = _network_key(parts, today, n)
    with _NETWORK_CACHE_LOCK:
        hit = _NETWORK_CACHE.get(key)
    if hit is None:
        _simulate_network(parts, today, n)
        hit = net.project_network(parts["nodes"], parts["links"], parts["samples"], start=today)
        with _NETWORK_CACHE_LOCK:
            if len(_NETWORK_CACHE) >= _NETWORK_CACHE_MAX:
                _NETWORK_CACHE.pop(next(iter(_NETWORK_CACHE)))           # oldest first (dicts keep insertion order)
            _NETWORK_CACHE[key] = hit
    return copy.deepcopy(hit)


def _latest_safe_po_dates(db: Session, project: Project, codes: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    runs = latest_runs(db, project.id, "A7", [f"item:{c}" for c in codes])
    for code in codes:
        run = runs.get(f"item:{code}")
        r = ((run.envelope or {}).get("result") or {}) if run else {}
        out[code] = {"latest_safe_po_date": r.get("latest_safe_po_date"), "po_overdue": r.get("po_overdue"),
                     "place_po_text": r.get("place_po_text")}
    return out


def critical_path(db: Session, project: Project, today: date | None = None, n: int | None = None) -> dict[str, Any]:
    """A7-03 for `GET /projects/{id}/critical-path`: the project's items as network nodes, `schedule_links` as edges,
    CPM on the plan (required-on-site date, else the simulated P50 arrival) and a joint Monte Carlo. The ranking
    (delay caused) carries each item's latest safe PO date, the primary answer."""
    today = today or date.today()
    n = n or int(load_yaml("risk.yaml")["joint"]["simulations"])
    parts = _network_parts(db, project, today, n, simulate=False)
    links = parts["links"]
    base = {"start_date": today.isoformat(), "excluded": parts["excluded"], "dropped_links": parts["dropped"],
            "links": [{"pred": lk.pred, "succ": lk.succ, "lag_days": lk.lag_days} for lk in links]}
    if not parts["inputs"]:
        return {**base, "cpm": {"nodes": [], "critical_path": [], "finish_date": None}, "mc": {}, "ranking": []}
    res = {**base, **_project_network_cached(parts, today, n),
           "plan_basis": "required-on-site date where set, else the simulated P50 arrival"}
    po = _latest_safe_po_dates(db, project, [r["item"] for r in res["ranking"]])
    res["ranking"] = [{**r, **po[r["item"]]} for r in res["ranking"]]
    return res


def item_network(db: Session, project: Project, item: Item, today: date | None = None, n: int = 500) -> dict[str, Any] | None:
    """The `network=` argument of A8 / recovery what-ifs for one item, or None without a lead-time estimate."""
    today = today or date.today()
    parts = _network_parts(db, project, today, n)
    inp = parts["inputs"].get(item.code)
    if inp is None:
        return None
    return {"nodes": parts["nodes"], "links": parts["links"], "samples": parts["samples"], "item": item.code,
            "current_lead_weeks": (inp.lead_weeks or {}).get("p50"),
            "inputs": parts["inputs"], "start": today}


RECOVERY_ACTIONS = ("expedite_fabrication", "reroute", "alternative")


def recovery_whatifs(db: Session, project: Project, item: Item, today: date | None = None,
                     alternative_weeks: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A7-04 for the item: expedite / reroute / alternative, each with before/after P80 finish and days saved."""
    from app.agents.a7_delivery_risk import network as net
    nw = item_network(db, project, item, today)
    if nw is None:
        return []
    opts: list[dict[str, Any]] = [{"item": item.code, "action": "expedite_fabrication",
                         "over": {"expedite_pct": load_yaml("risk.yaml")["expedite_default_pct"]}}]
    lane = next((x for x in load_yaml("lanes.yaml")["lanes"] if x["code"] == item.lane_code), None)
    if lane and lane.get("alternative"):
        opts.append({"item": item.code, "action": "reroute",
                     "over": {"sea_base_days": lane["alternative"]["base_transit_days"],
                              "avoid_locations": [x for x in lane["legs"] if x not in lane["alternative"]["legs"]]}})
    if alternative_weeks:
        opts.append({"item": item.code, "action": "alternative", "over": {"lead_weeks": alternative_weeks}})
    return net.recovery_options(nw["nodes"], nw["links"], nw["inputs"], opts, n=500,
                                seed=get_settings().risk_random_seed, start=nw["start"])


def on_risk_needed(db: Session, project: Project, item: Item, what_if: dict[str, Any] | None = None, trigger: str = "event",
                   today: date | None = None) -> Envelope | None:
    """A7 (what-if runs are pure computation and never chain); then (item graph) A8 when the late chance is high."""
    if not what_if and not IN_GRAPH.get():
        from app.conductor import graphs
        out = graphs.run_item(db, project, item, "risk", trigger=trigger, today=today)
        if out is not None:
            r = db.get(AgentRun, out["a7_run_id"]) if out.get("a7_run_id") else None
            return Envelope.model_validate(r.envelope) if r is not None else None
    if not allowed(db, "A7", trigger != "user", project):
        return None
    inp = risk_inputs(db, project, item, today)
    if inp is None:
        return None
    env = DeliveryRiskAgent().run(inp, what_if=what_if)
    if what_if:                                             # what-if runs are not stamped on the passport
        return env
    from app.persist import write_route
    write_route(db, item)
    if isinstance(env.result, dict):                         # A6-07: world version + "why" chain on the A7 result (additive)
        from app.agents.a6_global_watch.agent import a7_world_chain
        env.result["world_version"], env.result["why_events"] = a7_world_chain(inp.events, env.result.get("expected_delay_days"))
    record(db, project, env, f"item:{item.code}", "risk_updated", trigger, item=item)
    events.publish("risk.updated", {"project_id": project.id, "subject": f"item:{item.code}", "summary": env.summary})
    if env.status == "ok":
        chain(db, "RISK_UPDATED", project, item_id=item.id, p_late=env.result["p_late"])       # -> A8 when high
    return env


def on_risk_updated(db: Session, project: Project, item: Item, payload: dict[str, Any]) -> None:
    thr = float(runtime_config.get(db, "agents.A8.trigger_p_late"))
    if payload.get("p_late", 0) >= thr and latest_run(db, project.id, "A8", f"item:{item.code}") is None:
        on_alternatives_needed(db, project, item)


def specified_product(spec_doc: Any) -> dict[str, Any] | None:
    """`Part number:` / `Manufacturer:` lines of the specification, when written there."""
    found: dict[str, str] = {}
    parts: set[str] = set()
    for ln in spec_doc.clean_lines():
        m = re.match(r"^(part\s*number|manufacturer)\s*:\s*(.+)$", ln.text, re.I)
        if not m:
            continue
        is_part = m.group(1).lower().startswith("part")
        val = m.group(2).strip()
        if is_part:
            parts.add(val.lower())
        found.setdefault("part_number" if is_part else "manufacturer", val)
    if len(parts) > 1:                  # several parts in one package spec: no single baseline fits every item
        return None
    return found if found.get("part_number") else None


def _a8_network(db: Session, project: Project, item: Item) -> dict[str, Any] | None:
    try:
        return item_network(db, project, item)
    except ValueError:                    # a cycle in the schedule links: no days-saved figure, the agent says so
        return None


def on_alternatives_needed(db: Session, project: Project, item: Item, trigger: str = "event",
                           search_web: bool = False) -> AgentRun | None:
    """`search_web`: also fetch catalogue datasheets from the web (TRACK03 Step 8; off unless ALTERNATIVES_WEB_SEARCH=on)."""
    if not allowed(db, "A8", trigger != "user", project) or not runtime_config.get(db, "features.alternatives"):
        return None
    spec = db.scalar(select(Document).where(Document.package_id == item.package_id, Document.kind == "spec")) if item.package_id else None
    if spec is None:
        return None
    lib = [(_parsed(d), d.meta or {}) for d in db.scalars(select(Document).where(Document.project_id == project.id, Document.kind == "datasheet"))]
    pkg = db.get(Package, item.package_id)
    if pkg is None:
        return None
    spec_doc = _parsed(spec)
    notes: list[str] = []
    if search_web:
        from app.agents.a8_alternatives.web_catalogue import web_library
        found, notes = web_library(pkg.category, item.rating_class)
        lib += found
    env = AlternativesAgent().run(item.code, spec_doc, lib, category=pkg.category, bench_category=item.category or "MV switchgear",
                                  rating=item.rating_class, specified=specified_product(spec_doc),
                                  network=_a8_network(db, project, item))
    env.warnings = [*env.warnings, *notes]
    return record(db, project, env, f"item:{item.code}", "alternatives_found", trigger, item=item, package=pkg)


# --------------------------------------------------------------------------- Global Watch


# --------------------------------------------------------------------------- beat


# --------------------------------------------------------------------------- weekly digest (UJ-15)


# --------------------------------------------------------------------------- other 8.4 events
def on_submittal_event(db: Session, project: Project, item: Item | None, payload: dict[str, Any]) -> None:
    """SUBMITTAL_RECEIVED from A1 / upload: payload {item_id, spec_document_id, submittal_document_id}."""
    if item is None:
        return
    spec, sub = db.get(Document, payload.get("spec_document_id")), db.get(Document, payload.get("submittal_document_id"))
    if spec is not None and sub is not None:
        on_submittal_received(db, project, item, spec, sub)


def on_schedule_updated(db: Session, project: Project, item: Item | None, payload: dict[str, Any]) -> None:
    """SCHEDULE_UPDATED: re-link the item (aliases, route) and run A7 for it (its date or float changed)."""
    from app.persist import record_alias, write_route

    if item is None:
        return
    write_route(db, item)
    if item.name:
        record_alias(db, item, item.name, "schedule", source_ref=item.code, confidence=1.0)
    on_risk_needed(db, project, item)


def on_project_files_uploaded(db: Session, project: Project, payload: dict[str, Any]) -> None:
    """PROJECT_FILES_UPLOADED: files are parsed on upload; here the record linker results are stored
    (owner membership, routes, aliases) for whatever items exist."""
    from app.persist import sync_project

    sync_project(db, project)
    durable_step(db, project, "PROJECT_FILES_UPLOADED", "linked", files=payload.get("document_ids", []))
