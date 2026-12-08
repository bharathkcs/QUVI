"""Items (UJ-10, UJ-12), agents/runs, Ask why, Global Watch + alerts (UJ-11), integrations (UJ-05), settings (UJ-13)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from starlette.concurrency import run_in_threadpool
import logging

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import runtime_config, services
from app.api.common import own_item, own_project, paginate
from app.api.email_intake import process_email as process_email
from app.conductor import workflow
from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.ml.train import MODELS
from app.models import (
    AgentRun,
    Alert,
    AskMessage,
    Document,
    Integration,
    Item,
    Package,
    PassportEvent,
    User,
    WatchEventRow,
    now,
)
from app.notify import service as notify
from app.rag.ask import ask as ask_service

log = logging.getLogger("pdesk")
router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ items
@router.get("/items/{item_id}", response_model=None)
def get_item(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.api.routes_core import item_out
    p, it = own_item(db, user, item_id)
    out = item_out(it)
    for code, key in (("A4", "submittal"), ("A5", "lead_time"), ("A7", "risk"), ("A8", "alternatives")):
        r = workflow.latest_run(db, p.id, code, f"item:{it.code}")
        out[key] = r.envelope if r else None
    out["alerts"] = [{"id": a.id, "severity": a.severity, "message": a.message, "status": a.status}
                     for a in db.scalars(select(Alert).where(Alert.project_id == p.id)) if it.code in (a.affected_items or [])]
    return out


@router.get("/items/{item_id}/passport", response_model=None)
def passport(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    p, it = own_item(db, user, item_id)
    evs = list(db.scalars(select(PassportEvent).where(PassportEvent.project_id == p.id, PassportEvent.item_id == it.id)))
    if it.package_id:            # package-level stamps (vendor checked, bids leveled) belong on the item's timeline too
        evs += list(db.scalars(select(PassportEvent).where(PassportEvent.package_id == it.package_id, PassportEvent.item_id.is_(None))))
    evs.sort(key=lambda e: e.created_at)
    return [{"at": e.created_at, "agent": e.agent, "event": e.event_type, "summary": e.summary, "confidence": e.confidence,
             "status": e.status, "run_id": e.run_id} for e in evs]


@router.post("/items/{item_id}/submittals", response_model=None)
async def upload_submittal(
    item_id: str, file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_session)
) -> dict[str, Any] | None:
    p, it = own_item(db, user, item_id)
    spec = db.scalar(select(Document).where(Document.package_id == it.package_id, Document.kind == "spec")) if it.package_id else None
    if spec is None:
        raise HTTPException(422, "Upload the spec for this item's package first.")
    pkg = db.get(Package, it.package_id)
    data = await file.read()

    def work() -> AgentRun | None:  # parsing + the Submittal check run are CPU-heavy: keep them off the event loop
        sub = services.ingest_document(db, p, "submittal", file.filename or "submittal.pdf", data, package=pkg, item=it)
        return workflow.on_submittal_received(db, p, it, spec, sub, trigger="user")  # SUBMITTAL_RECEIVED

    run = await run_in_threadpool(work)
    db.commit()
    if run is None:
        raise HTTPException(409, "Submittal Check is paused by the administrator.")
    return run.envelope


@router.get("/items/{item_id}/lead-time", response_model=None)
def lead_time(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | None:
    p, it = own_item(db, user, item_id)
    r = workflow.latest_run(db, p.id, "A5", f"item:{it.code}")
    if r is None:
        r = workflow.on_lead_time_needed(db, p, it, trigger="user")
        db.commit()
    if r is None:
        raise HTTPException(404, "No lead-time estimate: set the item's category and vendor quote.")
    return r.envelope


@router.get("/items/{item_id}/risk", response_model=None)
def risk(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p, it = own_item(db, user, item_id)
    if it.required_on_site is None:
        raise HTTPException(422, "Add the required-on-site date for this item first.")  # AC-02.1
    r = workflow.latest_run(db, p.id, "A7", f"item:{it.code}")
    if r is None:
        raise HTTPException(404, "No risk run yet: a lead-time estimate is needed first.")
    envelope = r.envelope or {}
    res = envelope.get("result") or {}
    return {**envelope, "world_version": res.get("world_version") or r.world_version, "why_events": res.get("why_events", [])}


class AlternativeWeeks(BaseModel):
    """Lead-time quantiles in weeks for an alternative product."""

    model_config = ConfigDict(extra="forbid")
    p10: float = Field(ge=0, le=520)
    p50: float = Field(ge=0, le=520)
    p90: float = Field(ge=0, le=520)


class WhatIfIn(BaseModel):
    actions: list[str] = Field(default_factory=list)  # fast_track_review | expedite_fabrication | air_freight | reroute | alternative
    expedite_pct: float | None = None
    alternative_weeks: AlternativeWeeks | None = None


@router.post("/items/{item_id}/risk/what-if", response_model=None)
def what_if(item_id: str, body: WhatIfIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.config import load_yaml

    p, it = own_item(db, user, item_id)
    ov: dict[str, Any] = {}
    for a in body.actions:
        if a == "fast_track_review":
            ov["review_mode"] = 7
        elif a == "expedite_fabrication":
            ov["expedite_pct"] = body.expedite_pct or load_yaml("risk.yaml")["expedite_default_pct"]
        elif a == "air_freight":
            ov["ship_mode"] = "air"
        elif a == "reroute":
            lane = next((l for l in load_yaml("lanes.yaml")["lanes"] if l["code"] == it.lane_code), None)
            if lane and lane.get("alternative"):
                ov["sea_base_days"] = lane["alternative"]["base_transit_days"]
                ov["avoid_locations"] = [x for x in lane["legs"] if x not in lane["alternative"]["legs"]]
        elif a == "alternative" and body.alternative_weeks:
            ov["lead_weeks"] = body.alternative_weeks.model_dump()
        else:
            raise HTTPException(422, f"Unknown or unavailable action '{a}'.")
    base = workflow.latest_run(db, p.id, "A7", f"item:{it.code}")
    env = workflow.on_risk_needed(db, p, it, what_if=ov, trigger="user")
    if env is None:
        raise HTTPException(422, "Risk can't be computed for this item yet.")
    out = env.model_dump()
    if base:
        out["result"]["baseline_p_late"] = (base.envelope or {})["result"]["p_late"]
    return out


class RecoveryIn(BaseModel):
    alternative_weeks: AlternativeWeeks | None = None


@router.post("/items/{item_id}/risk/recovery", response_model=None)
def recovery(
    item_id: str, body: RecoveryIn, user: User = Depends(current_user), db: Session = Depends(get_session)
) -> dict[str, Any]:
    """A7-04: expedite / reroute / alternative, each with the project P80 finish before and after (pure computation)."""
    p, it = own_item(db, user, item_id)
    try:
        options = workflow.recovery_whatifs(db, p, it, alternative_weeks=body.alternative_weeks.model_dump() if body.alternative_weeks else None)
    except ValueError as e:  # a cycle in the schedule links
        raise HTTPException(422, str(e)) from e
    return {"item_code": it.code, "options": options}


@router.get("/items/{item_id}/alternatives", response_model=None)
def alternatives(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | None:
    p, it = own_item(db, user, item_id)
    r = workflow.latest_run(db, p.id, "A8", f"item:{it.code}")
    if r is None:
        r = workflow.on_alternatives_needed(db, p, it, trigger="user")
        db.commit()
    if r is None:
        raise HTTPException(404, "Alternatives need the item's package spec.")
    return r.envelope


@router.post("/projects/{project_id}/datasheets", response_model=None)
async def upload_datasheet(
    project_id: str,
    file: UploadFile = File(...),
    source_url: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict[str, str]:
    p = own_project(db, user, project_id)
    d = services.ingest_document(db, p, "datasheet", file.filename or "datasheet.pdf", await file.read(), meta={"source_url": source_url})
    db.commit()
    return {"id": d.id, "filename": d.filename}


# ------------------------------------------------------------------ agents + runs
@router.get("/agents", response_model=None)
def agents(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    p = own_project(db, user, project_id)
    out = []
    for code, name in runtime_config.AGENTS.items():
        mode = runtime_config.agent_mode(db, code)
        if mode == "disabled":
            continue  # disabled agents disappear from the strip
        r = db.scalar(
            select(AgentRun).where(AgentRun.project_id == p.id, AgentRun.agent.like(f"{code}%")).order_by(AgentRun.started_at.desc()).limit(1)
        )
        status = (
            "paused"
            if mode == "paused"
            else (
                "done"
                if r and r.status in ("ok",)
                else "waiting_for_you"
                if r and r.status == "needs_human"
                else "failed"
                if r and r.status == "failed"
                else "idle"
                if r is None
                else "done"
            )
        )
        out.append(
            {
                "code": code,
                "name": name,
                "mode": mode,
                "status": status,
                "message": "Paused by administrator" if mode == "paused" else None,
                "last_run": {"id": r.id, "summary": (r.envelope or {}).get("summary"), "at": r.started_at} if r else None,
            }
        )
    return out


class ManualRunIn(BaseModel):
    project_id: str
    subject: str  # package code, item code, or "watch"


@router.post("/agents/{code}/run", response_model=None)
def run_agent(code: str, body: ManualRunIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, list[str]]:
    p = own_project(db, user, body.project_id)
    code = code.upper()
    if not workflow.allowed(db, code, automatic=False):
        raise HTTPException(409, f"{runtime_config.AGENTS.get(code, code)} is paused or disabled by the administrator.")
    pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == body.subject))
    it = db.scalar(select(Item).where(Item.project_id == p.id, Item.code == body.subject))
    res = None
    if code == "A2" and pkg:
        workflow.run_a2_for_package(db, p, pkg, workflow.open_bids(db, pkg), trigger="user")
        res = {"assessed": [b.vendor_name for b in workflow.open_bids(db, pkg)]}
    elif code == "A3" and pkg:
        r = workflow.run_a3(db, p, pkg, trigger="user")
        res = r.envelope if r else None
    elif code == "A5" and it:
        r = workflow.on_lead_time_needed(db, p, it, trigger="user")
        res = r.envelope if r else None
    elif code == "A6":
        e = workflow.on_watch_poll(db, p, trigger="user")
        res = e.model_dump() if e else None
    elif code == "A7" and it:
        e = workflow.on_risk_needed(db, p, it, trigger="user")
        res = e.model_dump() if e else None
    elif code == "A8" and it:
        r = workflow.on_alternatives_needed(db, p, it, trigger="user")
        res = r.envelope if r else None
    else:
        raise HTTPException(422, f"Can't run {code} for '{body.subject}'.")
    db.commit()
    if res is None:
        raise HTTPException(422, "Not enough inputs to run this agent yet.")
    return res


@router.get("/runs/{run_id}", response_model=None)
def get_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    r = db.get(AgentRun, run_id)
    if r is None or r.project_id is None:
        raise HTTPException(404, "Run not found.")
    own_project(db, user, r.project_id)
    return {
        "id": r.id,
        "agent": r.agent,
        "subject": r.subject_key,
        "status": r.status,
        "trigger": r.trigger,
        "started_at": r.started_at,
        "latency_ms": r.latency_ms,
        "envelope": r.envelope,
    }


@router.get("/runs", response_model=None)
def list_runs(
    project_id: str,
    agent: str | None = None,
    status: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    q = select(AgentRun).where(AgentRun.project_id == p.id)
    if agent:
        q = q.where(AgentRun.agent.like(f"{agent}%"))
    if status:
        q = q.where(AgentRun.status == status)
    if cursor:
        q = q.where(AgentRun.started_at < datetime.fromisoformat(cursor))
    rows = list(db.scalars(q.order_by(AgentRun.started_at.desc()).limit(min(limit, 200))))
    return {
        "items": [
            {
                "id": r.id,
                "agent": r.agent,
                "subject": r.subject_key,
                "status": r.status,
                "summary": (r.envelope or {}).get("summary"),
                "started_at": r.started_at,
                "latency_ms": r.latency_ms,
            }
            for r in rows
        ],
        "next_cursor": rows[-1].started_at.isoformat() if len(rows) == min(limit, 200) else None,
        "conductor_steps": workflow.STEP_LOG[-50:],
        "dead_letter": dead_letter(db, p.id),
    }


def dead_letter(db: Session, project_id: str) -> list[dict[str, Any]]:
    """NFR-03: events that failed after all retries, with a readable error (Activity log)."""
    from app.models import OutboxEvent

    return [
        {"id": e.id, "event": e.event, "attempts": e.attempts, "error": (e.error or "").splitlines()[0], "at": e.created_at}
        for e in db.scalars(select(OutboxEvent).where(OutboxEvent.project_id == project_id, OutboxEvent.status == "failed"))
    ]


@router.post("/runs/dead-letter/{event_id}/retry", response_model=None)
def retry_event(event_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str | None]:
    from app.conductor.outbox import process
    from app.models import OutboxEvent

    ev = db.get(OutboxEvent, event_id)
    if ev is None:
        raise HTTPException(404, "Event not found.")
    own_project(db, user, ev.project_id)
    ev.status, ev.attempts = "pending", 0
    db.flush()
    status = process(db, ev.id)
    db.commit()
    return {"id": ev.id, "status": status, "error": ev.error}


# ------------------------------------------------------------------ Ask why
class AskIn(BaseModel):
    project_id: str
    question: str = Field(min_length=3, max_length=1000)
    scope: dict[str, Any] | None = None  # e.g. {"agent": ["A3_bid_leveling"]}
    session_id: str | None = None


@router.post("/ask", response_model=None)
def ask(body: AskIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, body.project_id)
    if not runtime_config.get(db, "features.ask_why"):
        raise HTTPException(403, "Ask why is turned off by the administrator.")
    import time

    from app.models import AskSession
    from app.rag.memory import history_for

    t0 = time.perf_counter()
    # build (and persist chunks for) the index before this request writes anything: chunk rows are synced in their
    # own session, and on SQLite an open write here would lock them out
    idx = services.project_index(db, p)
    # 10.8: a session belongs to one user and one project; an unknown or foreign id starts a new session
    sess = db.get(AskSession, body.session_id) if body.session_id else None
    if sess is None or sess.user_id != user.id or sess.project_id != p.id:
        sess = AskSession(user_id=user.id, project_id=p.id, scope=body.scope)
        db.add(sess)
        db.flush()
    hist = history_for(db, sess)
    out = ask_service(idx, body.question, body.scope, history=hist)
    tech = out.get("technical") or {}
    tech["memory"] = {"turns_in_context": len(hist["turns"]), "summarised": bool(hist["summary"])}
    flag = "features.tech_details_panel"  # "Show technical details" switch (env default + console)
    if not get_settings().feature_tech_details_panel or (flag in runtime_config.REGISTRY and not runtime_config.get(db, flag)):
        tech = {"hidden": True, "reason": "The technical details panel is switched off."}
    out |= {"session_id": sess.id, "latency_ms": int((time.perf_counter() - t0) * 1000), "technical": tech}
    db.add(
        AskMessage(
            project_id=p.id,
            user_id=user.id,
            session_id=sess.id,
            question=body.question,
            answer=out,
            status=out.get("status"),
            confidence=out.get("confidence"),
            llm_call_ids=out.get("llm_call_ids") or [],
        )
    )
    db.commit()
    return out


@router.get("/ask/sessions/{session_id}", response_model=None)
def ask_history(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from app.models import AskSession

    sess = db.get(AskSession, session_id)
    if sess is not None and sess.user_id != user.id:
        raise HTTPException(404, "Session not found.")
    rows = list(
        db.scalars(select(AskMessage).where(AskMessage.session_id == session_id, AskMessage.user_id == user.id).order_by(AskMessage.created_at))
    )
    return [{"question": r.question, "answer": r.answer, "status": r.status, "confidence": r.confidence, "at": r.created_at} for r in rows]


# ------------------------------------------------------------------ Global Watch + alerts
@router.get("/watch/events", response_model=None)
def watch_events(
    project_id: str,
    since: datetime | None = None,
    min_severity: int = 0,
    location: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    own_project(db, user, project_id)
    q = select(WatchEventRow).where(WatchEventRow.severity_final >= min_severity)
    if since:
        q = q.where(WatchEventRow.created_at >= since)
    if location:
        q = q.where(WatchEventRow.location == location)
    return [r.data | {"id": r.id} for r in db.scalars(q.order_by(WatchEventRow.severity_final.desc()))]


@router.post("/watch/poll", response_model=None)
def watch_poll(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    env = workflow.on_watch_poll(db, p, trigger="user")
    db.commit()
    if env is None:
        raise HTTPException(409, "Global Watch is paused or turned off.")
    return env.model_dump()


def alert_out(db: Session, a: Alert) -> dict[str, Any]:
    ev = db.scalar(select(WatchEventRow).where(WatchEventRow.group_id == a.group_id))
    return {
        "id": a.id,
        "severity": a.severity,
        "message": a.message,
        "channels": a.channels,
        "affected_items": a.affected_items,
        "status": a.status,
        "snooze_until": a.snooze_until,
        "created_at": a.created_at,
        "event": ev.data if ev else None,
    }


@router.get("/alerts", response_model=None)
def alerts(
    project_id: str,
    response: Response,
    limit: int | None = None,
    cursor: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> list[Any]:
    p = own_project(db, user, project_id)
    return paginate(
        [alert_out(db, a) for a in db.scalars(select(Alert).where(Alert.project_id == p.id).order_by(Alert.severity.desc()))], response, limit, cursor
    )


def _own_alert(db: Session, user: User, aid: str) -> Alert:
    a = db.get(Alert, aid)
    if a is None:
        raise HTTPException(404, "Alert not found.")
    own_project(db, user, a.project_id)
    return a


@router.post("/alerts/{aid}/ack", response_model=None)
def ack(aid: str, useful: bool | None = None, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    a = _own_alert(db, user, aid)
    a.status = "handled"
    db.commit()
    return alert_out(db, a)


class SnoozeIn(BaseModel):
    hours: int = Field(default=4, ge=1, le=72)


@router.post("/alerts/{aid}/snooze", response_model=None)
def snooze(aid: str, body: SnoozeIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    a = _own_alert(db, user, aid)
    a.status, a.snooze_until = "snoozed", now() + timedelta(hours=body.hours)
    db.commit()
    return alert_out(db, a)


# ------------------------------------------------------------------ integrations (UJ-05)
def _mailbox_status(integ: Integration | None) -> dict[str, Any] | None:
    """Step 2: "Last checked hh:mm, N emails read", or the poll error (bad password -> Reconnect)."""
    if integ is None:
        return None
    cfg = integ.config or {}
    return {"status": integ.status, "last_checked_at": cfg.get("last_checked_at"), "last_read": cfg.get("last_read"), "error": cfg.get("last_error")}


def gmail_ready(db: Session) -> bool:
    from app.api.routes_gmail import gmail_ready as ready
    return ready(db)


@router.get("/integrations", response_model=None)
def integrations(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    rows = {i.provider: i for i in db.scalars(select(Integration).where(Integration.user_id == user.id))}
    return {
        "email": {p: {"connected": p in rows, "status": rows[p].status if p in rows else None} for p in ("gmail", "outlook", "imap")},
        "imap_account": (rows["imap"].config or {}).get("user") if "imap" in rows else None,
        "imap_status": _mailbox_status(rows.get("imap")),
        "gmail_oauth_configured": gmail_ready(db),
        "outlook_oauth_configured": bool(os.getenv("MS_CLIENT_ID")),
        "smtp_configured": bool(os.getenv("SMTP_HOST")),
        "twilio_configured": bool(os.getenv("TWILIO_ACCOUNT_SID")),
        "scopes": {"gmail": ["https://www.googleapis.com/auth/gmail.readonly"], "outlook": ["Mail.Read", "offline_access"]},
    }  # AC-05.1


class ImapIn(BaseModel):
    host: str = Field(min_length=3, max_length=200)
    user: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=500)
    folder: str = Field("INBOX", min_length=1, max_length=100)


@router.post("/integrations/imap", response_model=None)
def connect_imap(body: ImapIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str]:
    """Connect a purchase mailbox over IMAP (read-only). Signs in once to prove the details work, then stores the password
    encrypted (TOKEN_ENCRYPTION_KEY) so polling survives restarts. Only mail arriving after this moment is read."""
    from app.agents.a1_intake.mail_providers import IMAPProvider
    from app.api.routes_admin import _fernet

    host, login = body.host.strip(), body.user.strip()
    try:
        start = IMAPProvider(host, login, body.password, body.folder).latest_uid()
    except Exception as e:  # broad-except: any sign-in / network failure becomes one clear message
        log.warning("imap connect failed for %s: %s", host, type(e).__name__)
        raise HTTPException(422, "Could not sign in to that mailbox. For Gmail: turn on IMAP in Gmail settings and use an "
                                 "app password (not your normal password); host imap.gmail.com.") from e
    try:
        sealed = _fernet().encrypt(body.password.encode()).decode()
    except (ValueError, TypeError) as e:  # missing or malformed TOKEN_ENCRYPTION_KEY
        raise HTTPException(422, "The server has no TOKEN_ENCRYPTION_KEY, so it cannot store a mailbox password safely.") from e
    for old in db.scalars(select(Integration).where(Integration.user_id == user.id, Integration.provider == "imap")):
        db.delete(old)
    db.add(Integration(user_id=user.id, provider="imap", cursor=str(start),
                       config={"host": host, "user": login, "folder": body.folder, "password_enc": sealed}))
    db.commit()
    return {"provider": "imap", "status": "connected", "reading_from": "new mail only"}


def imap_password(user_id: str, config: dict[str, Any]) -> str | None:
    """The stored (encrypted) mailbox password; the in-memory value is only a fallback for old connections."""
    if config.get("password_enc"):
        from app.api.routes_admin import _fernet
        return _fernet().decrypt(config["password_enc"].encode()).decode()
    return _IMAP_SECRETS.get(user_id)


_IMAP_SECRETS: dict[str, str] = {}


@router.delete("/integrations/{provider}", response_model=None)
def disconnect(provider: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str]:
    for i in db.scalars(select(Integration).where(Integration.user_id == user.id, Integration.provider == provider)):
        db.delete(i)
    db.commit()
    return {"provider": provider, "status": "disconnected"}


@router.post("/integrations/test-alert", response_model=None)
def test_alert(user: User = Depends(current_user)) -> list[dict[str, Any]]:
    out = [notify.send_email(user.email, "QUVI test alert", "This is a test alert.")]
    if user.phone:
        out.append(notify.send_sms(user.phone, "QUVI test alert"))
    return out


class InboundEmail(BaseModel):
    project_id: str
    provider: str = "upload"
    provider_message_id: str
    sender: str
    subject: str
    body: str = ""


@router.post("/intake/email", response_model=None)
async def intake_email(
    meta: str, files: list[UploadFile] = File(default=[]), user: User = Depends(current_user), db: Session = Depends(get_session)
) -> dict[str, Any]:
    """One email through the A1 email pipeline (the pollers call the same function)."""
    try:
        m = InboundEmail.model_validate_json(meta)  # W8: schema-validated, never a raw json.loads dict
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False, include_input=False)) from None
    p = own_project(db, user, m.project_id)
    atts = [(f.filename or "file", await f.read()) for f in files]
    return process_email(db, p, m.model_dump(), atts)


# ------------------------------------------------------------------ settings (UJ-13) + ops
# Per-user and per-project preferences kept in the `settings` table (scope user|project). Closed list, typed.
USER_PREFS = {
    "notify.min_severity": (int, 1, 10),
    "notify.quiet_hours": (str, r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$", None),
    "notify.daily_digest": (bool, None, None),
    "ui.density": (str, r"^(comfortable|compact)$", None),
    "ui.show_technical_details": (bool, None, None),
}
PROJECT_PREFS = {
    "leadtime.buffer_days": (int, 0, 120),
    "leveling.default_currency": (str, r"^[A-Z]{3}$", None),
    "watch.min_alert_severity": (int, 1, 10),
}


def _check_pref(table: dict[str, Any], key: str, value: Any) -> None:
    import re as _re

    if key not in table:
        raise HTTPException(422, f"'{key}' is not a setting you can change here.")
    typ, a, b = table[key]
    if (
        typ is bool
        and not isinstance(value, bool)
        or typ is int
        and (not isinstance(value, int) or isinstance(value, bool))
        or typ is str
        and not isinstance(value, str)
    ):
        raise HTTPException(422, f"{key} must be {typ.__name__}.")
    if typ is int and not (a <= value <= b):
        raise HTTPException(422, f"{key} must be between {a} and {b}.")
    if typ is str and a and not _re.fullmatch(a, value):
        raise HTTPException(422, f"{key} has the wrong format.")


def _prefs(db: Session, scope: str, scope_id: str) -> dict[str, Any]:
    from app.models import SettingRow

    return {r.key: r.value for r in db.scalars(select(SettingRow).where(SettingRow.scope == scope, SettingRow.scope_id == scope_id))}


def _ai_models() -> dict[str, Any]:
    cards = {}
    for d in sorted(MODELS.glob("*/model_card.json")):
        c = json.loads(d.read_text())
        cards[c["name"]] = {"version": c["version"], "active": c["active"], "metrics": c["metrics"], "limitations": c["limitations"]}
    try:
        from app.llm import router as llm

        st = llm.status()
    except Exception as e:  # router unavailable: report rules-only, never fail the page
        st = {"mode": "none", "roles": {}, "error": type(e).__name__}
    configured = st.get("mode") not in (None, "none") and any(r.get("available") for r in st.get("roles", {}).values())
    st.update(
        {
            "llm_configured": configured,
            "ml_models": cards,
            "note": None if configured else "No LLM is configured: extraction and Ask why run on deterministic rules; monthly LLM cost is 0.",
        }
    )
    return st


@router.get("/settings", response_model=None)
def settings(project_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    out = {
        "profile": {
            "name": user.name,
            "email": user.email,
            "theme": user.theme,
            "language": user.language,
            "phone": user.phone,
            "notify_channels": user.notify_channels,
        },
        "preferences": _prefs(db, "user", user.id),
        "preference_keys": sorted(USER_PREFS),
        "ai_models": _ai_models(),
        "about": {"app_version": "1.0.0"},
    }
    if project_id:
        p = own_project(db, user, project_id)
        out["project"] = {"id": p.id, "settings": _prefs(db, "project", p.id), "setting_keys": sorted(PROJECT_PREFS)}
    return out


class SettingsPatch(BaseModel):
    profile: dict[str, Any] | None = None
    preferences: dict[str, Any] | None = None
    project_id: str | None = None
    project_settings: dict[str, Any] | None = None


@router.patch("/settings", response_model=None)
def patch_settings(body: SettingsPatch, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    """Profile fields (same rules as PATCH /me), user preferences and project settings in one call; all-or-nothing."""
    from pydantic import ValidationError

    from app.api.routes_core import MeIn
    from app.models import SettingRow

    try:
        prof = MeIn(**(body.profile or {})).model_dump(exclude_none=True)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False)) from e
    for k, v in (body.preferences or {}).items():
        _check_pref(USER_PREFS, k, v)
    p = own_project(db, user, body.project_id) if body.project_id else None  # W8: a foreign project id is always 404
    if body.project_settings:
        if p is None:
            raise HTTPException(422, "project_id is required with project_settings.")
        for k, v in body.project_settings.items():
            _check_pref(PROJECT_PREFS, k, v)
    for k, v in prof.items():
        setattr(user, k, v)
    for scope, sid, values in (("user", user.id, body.preferences or {}), ("project", p.id if p else None, body.project_settings or {})):
        for k, v in values.items():
            row = db.scalar(select(SettingRow).where(SettingRow.scope == scope, SettingRow.scope_id == sid, SettingRow.key == k))
            if row is None:
                db.add(SettingRow(scope=scope, scope_id=sid, key=k, value=v))
            else:
                row.value, row.updated_at = v, now()
    db.commit()
    return settings(p.id if p else None, user, db)


@router.get("/settings/models", response_model=None)
def settings_models(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    return _ai_models()
