"""Admin console API (spec 22). Reached only through the secret URL; everything under
/api/v1/admin needs the signed `pd_admin` cookie; read-only sessions get 403 on writes."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, RootModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.analytics import client_ip, geo_status, truncate_ip
from app.api.admin_session import ADMIN_COOKIE as ADMIN_COOKIE
from app.api.admin_session import MAX_FAILS as MAX_FAILS
from app.api.admin_session import NOT_FOUND_HTML as NOT_FOUND_HTML
from app.api.admin_session import PREFIX as PREFIX
from app.api.admin_session import SEC_HEADERS as SEC_HEADERS
from app.api.admin_session import SESSION_H as SESSION_H
from app.api.admin_session import STATE as STATE
from app.api.admin_session import Admin as Admin
from app.api.admin_session import _actor as _actor
from app.api.admin_session import _admin_from_user as _admin_from_user
from app.api.admin_session import _console_page as _console_page
from app.api.admin_session import _log_access as _log_access
from app.api.admin_session import _record_admin_session as _record_admin_session
from app.api.admin_session import _signer as _signer
from app.api.admin_session import _State as _State
from app.api.admin_session import admin as admin
from app.api.admin_session import not_found as not_found
from app.api.admin_session import writer as writer
from app.api.admin_support import _fernet as _fernet
from app.api.admin_support import _llm_cost as _llm_cost
from app.api.admin_support import _user as _user
from app.api.admin_support import impact as impact
from app.api.admin_support import read_secret as read_secret
from app.config import REPO_ROOT, get_settings
from app.db import get_session
from app.deps import optional_user
from app.ml.train import MODELS, TRAINERS
from app.models import AdminAccess, AgentRun, Alert, AskMessage, AuditLog, ConfigEntry, Decision, Project, SecretRow, UsageEvent, User, now

router = APIRouter()
api = APIRouter(prefix="/api/v1/admin")


@router.get(f"/{PREFIX}", include_in_schema=False, response_model=None)
def open_console_signed_in(request: Request, user: User | None = Depends(optional_user), db: Session = Depends(get_session)) -> HTMLResponse:
    """W1: the console for a signed-in user whose email is in ADMIN_EMAILS / ADMIN_VIEW_EMAILS; 404 for everyone else."""
    found = _admin_from_user(user)
    if found is None:
        return not_found()
    _log_access(db, request, "ok")
    _record_admin_session(db, request, found.name, found.read_only)
    return _console_page()


@router.get(f"/{PREFIX}/{{token}}", include_in_schema=False, response_model=None)
def open_console(token: str, request: Request, db: Session = Depends(get_session)) -> HTMLResponse:
    if get_settings().auth_required:  # W1: the secret URL only works with AUTH_REQUIRED=false (tests/dev)
        return not_found()
    ip = client_ip(request)
    allow = os.getenv("ADMIN_IP_ALLOWLIST")
    if allow:
        import ipaddress

        if not any(ipaddress.ip_address(ip) in ipaddress.ip_network(c.strip(), strict=False) for c in allow.split(",") if c.strip()):
            _log_access(db, request, "allowlist_denied")
            return not_found()
    window = [t for t in STATE.fails[ip] if t > time.time() - 3600]
    STATE.fails[ip] = window
    if len(window) >= MAX_FAILS:
        _log_access(db, request, "blocked_ip")
        return not_found()
    h = hashlib.sha256(token.encode()).hexdigest()
    read_only = None
    if hmac.compare_digest(h, STATE.full_hash):
        read_only = False
    elif STATE.view_hash and hmac.compare_digest(h, STATE.view_hash):
        read_only = True
    if read_only is None:
        STATE.fails[ip].append(time.time())
        _log_access(db, request, "bad_token")
        return not_found()
    _log_access(db, request, "ok")
    _record_admin_session(db, request, None, read_only)
    resp = _console_page()
    resp.set_cookie(
        ADMIN_COOKIE,
        _signer().dumps({"ro": read_only, "gen": STATE.generation, "name": None}),
        max_age=SESSION_H * 3600,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
    return resp


class NameIn(BaseModel):
    name: str


@api.post("/session/name", response_model=None)
def session_name(body: NameIn, request: Request, response: Response, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    _record_admin_session(db, request, body.name.strip()[:80], a.read_only)
    response.set_cookie(
        ADMIN_COOKIE,
        _signer().dumps({"ro": a.read_only, "gen": STATE.generation, "name": body.name.strip()[:80]}),
        max_age=SESSION_H * 3600,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return {"name": body.name, "read_only": a.read_only}


@api.get("/whoami", response_model=None)
def whoami(a: Admin = Depends(admin)) -> dict[str, Any]:
    return a.model_dump()


# ------------------------------------------------------------------ overview


@api.get("/overview", response_model=None)
def overview(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    day = now() - timedelta(days=1)
    return {
        "active_users_today": db.scalar(select(func.count()).select_from(User).where(User.last_seen_at >= day)),
        "users": db.scalar(select(func.count()).select_from(User)),
        "projects": db.scalar(select(func.count()).select_from(Project)),
        "runs_today": db.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.started_at >= day)),
        "failed_runs_today": db.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.started_at >= day, AgentRun.status == "failed")),
        "open_alerts": db.scalar(select(func.count()).select_from(Alert).where(Alert.status == "open")),
        "ask_questions": db.scalar(select(func.count()).select_from(AskMessage)),
        "pending_decisions": db.scalar(select(func.count()).select_from(Decision).where(Decision.status == "pending")),
        "llm_cost_usd": _llm_cost(),
        "recent_changes": audit(a, db)[:10],
    }


# ------------------------------------------------------------------ config
@api.get("/config/registry", response_model=None)
def registry(a: Admin = Depends(admin)) -> list[dict[str, Any]]:
    return [
        {
            "key": s.key,
            "type": s.type,
            "default": s.default,
            "category": s.category,
            "description": s.description,
            "min": s.min,
            "max": s.max,
            "options": s.options,
            "locked": runtime_config.is_locked(s.key),
        }
        for s in runtime_config.REGISTRY.values()
    ]


@api.get("/config", response_model=None)
def config(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    return {k: runtime_config.get(db, k) for k in runtime_config.REGISTRY}


class SetIn(BaseModel):
    value: object
    reason: str | None = None


@api.put("/config/{key}", response_model=None)
def set_config(key: str, body: SetIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Sequence[Any]]:
    try:
        log = runtime_config.set_value(db, key, body.value, _actor(a, request), body.reason, truncate_ip(client_ip(request)))
    except runtime_config.ConfigError as e:
        raise HTTPException(422, str(e)) from e  # AC-AD-06
    db.commit()
    return {"key": key, "value": runtime_config.get(db, key), "audit_id": log.id, "message": "Live in a few seconds."}


@api.post("/config/{key}/preview", response_model=None)
def preview(key: str, body: SetIn, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, str]:
    try:
        runtime_config.validate(key, body.value)
    except runtime_config.ConfigError as e:
        raise HTTPException(422, str(e)) from e
    return {"impact": impact(db, key, body.value)}


@api.get("/agents", response_model=None)
def agents(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [
        {
            "code": c,
            "name": n,
            "mode": runtime_config.agent_mode(db, c),
            "settings": {k: runtime_config.get(db, k) for k in runtime_config.REGISTRY if k.startswith(f"agents.{c}.") and not k.endswith(".mode")},
        }
        for c, n in runtime_config.AGENTS.items()
    ]


@api.get("/features", response_model=None)
def features(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.llm.activities import truthy   # an environment default may be text ("on"/"off")
    return {k.split(".", 1)[1]: truthy(runtime_config.get(db, k)) for k in runtime_config.REGISTRY if k.startswith("features.")}


# ------------------------------------------------------------------ audit + revert
@api.get("/audit", response_model=None)
def audit(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [
        {
            "id": l.id,
            "actor": l.actor,
            "action": l.action,
            "target": l.target,
            "before": l.before,
            "after": l.after,
            "reverted_by": l.reverted_by,
            "at": l.at,
        }
        for l in db.scalars(select(AuditLog).order_by(AuditLog.at.desc()).limit(200))
    ]


@api.post("/audit/{audit_id}/revert", response_model=None)
def revert(audit_id: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Any]:
    log = db.get(AuditLog, audit_id)
    if log is None or log.action != "config.set":
        raise HTTPException(404, "No revertible change with that id.")
    new = runtime_config.set_value(db, log.target, log.before, _actor(a, request), reason=f"revert of {audit_id}")
    new.action = "config.revert"
    log.reverted_by = new.id
    db.commit()
    return {"key": log.target, "value": log.before, "audit_id": new.id}


@api.get("/access-log", response_model=None)
def access_log(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, datetime | str | None]]:
    return [
        {"path": r.path_redacted, "outcome": r.outcome, "ip": r.ip_trunc, "os": r.os, "browser": r.browser, "at": r.at}
        for r in db.scalars(select(AdminAccess).order_by(AdminAccess.at.desc()).limit(200))
    ]


# ------------------------------------------------------------------ secrets (AC-AD-07)


class SecretIn(BaseModel):
    value: str


@api.put("/secrets/{name}", response_model=None)
def put_secret(name: str, body: SecretIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    row = db.get(SecretRow, name) or SecretRow(name=name, ciphertext="", last4="")
    row.ciphertext, row.last4, row.updated_at = _fernet().encrypt(body.value.encode()).decode(), body.value[-4:], now()
    db.merge(row)
    db.add(AuditLog(actor=_actor(a, request), action="secret.set", target=name, before=None, after=f"****{body.value[-4:]}"))
    db.commit()
    from app import secret_store

    secret_store.forget(name)                         # the AI and Gmail use the new value within a second
    return {"name": name, "value": f"****{row.last4}"}


@api.get("/secrets", response_model=None)
def list_secrets(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return [{"name": s.name, "value": f"****{s.last4}", "updated_at": s.updated_at} for s in db.scalars(select(SecretRow))]


# ------------------------------------------------------------------ ML models (AC-AD-10)
@api.get("/ml-models", response_model=None)
def ml_models(a: Admin = Depends(admin)) -> list[Any]:
    return [json.loads(p.read_text()) for p in sorted(MODELS.glob("*/model_card.json"))]


class ActiveIn(BaseModel):
    active: bool


@api.patch("/ml-models/{name}", response_model=None)
def set_model_active(name: str, body: ActiveIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> Any:
    p = MODELS / name / "model_card.json"
    if not p.exists():
        raise HTTPException(404, "Model not found.")
    card = json.loads(p.read_text())
    if body.active and not card.get("passed_gate"):
        raise HTTPException(422, "This model failed its acceptance gate and cannot be activated.")
    before = card["active"]
    card["active"] = body.active
    p.write_text(json.dumps(card, indent=2))
    db.add(AuditLog(actor=_actor(a, request), action="model.activate", target=name, before=before, after=body.active))
    db.commit()
    return card


@api.post("/ml-models/{name}/retrain", response_model=None)
def retrain(name: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Any]:
    if name not in TRAINERS:
        raise HTTPException(404, "Model not found.")
    card = TRAINERS[name]()
    db.add(AuditLog(actor=_actor(a, request), action="model.retrain", target=name, before=None, after=card["metrics"]))
    db.commit()
    return card


# ------------------------------------------------------------------ users + projects
@api.get("/users", response_model=None)
def users(q: str | None = None, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    stmt = select(User)
    if q:
        stmt = stmt.where(User.email.contains(q.lower()) | User.name.contains(q))
    from app.models import SignInEvent

    counts = {uid: (n, last) for uid, n, last in db.execute(
        select(SignInEvent.user_id, func.count(SignInEvent.id), func.max(SignInEvent.at)).group_by(SignInEvent.user_id)).all()}
    return [
        {"id": u.id, "name": u.name, "email": u.email, "status": u.status, "last_seen_at": u.last_seen_at, "created_at": u.created_at,
         "sign_ins": counts.get(u.id, (0, None))[0], "last_sign_in": counts.get(u.id, (0, None))[1]}
        for u in db.scalars(stmt.order_by(User.created_at.desc()))
    ]


class BlockIn(BaseModel):
    reason: str | None = None


@api.post("/users/{uid}/block", response_model=None)
def block(uid: str, body: BlockIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    u = _user(db, uid)
    u.status, u.blocked_reason, u.session_epoch = "blocked", body.reason, u.session_epoch + 1
    db.add(AuditLog(actor=_actor(a, request), action="user.block", target=u.email, before="active", after=body.reason or "blocked"))
    db.commit()
    return {"id": u.id, "status": u.status}


@api.post("/users/{uid}/unblock", response_model=None)
def unblock(uid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    u = _user(db, uid)
    u.status, u.blocked_reason = "active", None
    db.add(AuditLog(actor=_actor(a, request), action="user.unblock", target=u.email, before="blocked", after="active"))
    db.commit()
    return {"id": u.id, "status": u.status}


@api.post("/users/{uid}/signout", response_model=None)
def signout(uid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Any]:
    u = _user(db, uid)
    u.session_epoch += 1
    db.add(AuditLog(actor=_actor(a, request), action="user.signout", target=u.email, before=None, after=None))
    db.commit()
    return {"id": u.id, "signed_out": True}


@api.post("/users/{uid}/reset-password", response_model=None)
def reset_password(uid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Any]:
    """W1: clear the user's password and end their sessions; their next login sets a new one."""
    u = _user(db, uid)
    u.password_hash, u.password_set_at, u.session_epoch = None, None, u.session_epoch + 1
    u.failed_attempts, u.first_failed_at, u.locked_until = 0, None, None
    db.add(AuditLog(actor=_actor(a, request), action="user.reset_password", target=u.email, before=None, after=None))
    db.commit()
    return {"id": u.id, "password_reset": True}


@api.delete("/users/{uid}", response_model=None)
def delete_user(uid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    u = _user(db, uid)
    email = u.email
    u.status, u.name, u.email, u.phone, u.session_epoch = "deleted", "Deleted user", f"deleted-{u.id}@invalid", None, u.session_epoch + 1
    db.add(AuditLog(actor=_actor(a, request), action="user.delete", target=email, before=None, after="anonymised"))
    db.commit()
    return {"id": u.id, "status": "deleted"}


@api.get("/projects", response_model=None)
def projects(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, datetime | bool | str | Any]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "owner": owner.email if (owner := db.get(User, p.created_by)) else None,
            "archived": p.archived,
            "is_demo": p.is_demo,
            "created_at": p.created_at,
        }
        for p in db.scalars(select(Project))
    ]


@api.post("/projects/{pid}/archive", response_model=None)
def archive(pid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, bool | str | Any]:
    p = db.get(Project, pid) or (_ for _ in ()).throw(HTTPException(404, "Project not found."))
    p.archived = True
    db.add(AuditLog(actor=_actor(a, request), action="project.archive", target=p.name, before=False, after=True))
    db.commit()
    return {"id": p.id, "archived": True}


@api.post("/projects/{pid}/restore", response_model=None)
def restore(pid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, bool | str | Any]:
    p = db.get(Project, pid) or (_ for _ in ()).throw(HTTPException(404, "Project not found."))
    p.archived = False
    db.add(AuditLog(actor=_actor(a, request), action="project.restore", target=p.name, before=True, after=False))
    db.commit()
    return {"id": p.id, "archived": False}


# ------------------------------------------------------------------ analytics
@api.get("/analytics/summary", response_model=None)
def analytics_summary(days: int = 30, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    since = now() - timedelta(days=days)
    ev = list(db.scalars(select(UsageEvent).where(UsageEvent.at >= since)))

    def count(attr: Any) -> dict[str, Any]:
        c: dict[str, Any] = defaultdict(int)
        for e in ev:
            c[getattr(e, attr) or "unknown"] += 1
        return dict(sorted(c.items(), key=lambda x: -x[1]))

    live = {e.user_id for e in ev if e.at.replace(tzinfo=timezone.utc) >= now() - timedelta(minutes=5) and e.user_id}
    return {
        "events": len(ev),
        "users": len({e.user_id for e in ev if e.user_id}),
        "live_now": len(live),
        "by_os": count("os"),
        "by_device": count("device"),
        "by_browser": count("browser"),
        "by_country": count("country"),
        "by_city": count("city"),
        "by_event": count("name"),
        "by_actor": count("actor_type"),
        "geoip": geo_status(),
    }


@api.get("/analytics/export", response_model=None)
def analytics_export(view: str | None = None, days: int = 30, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> StreamingResponse:
    if view and view != "events":  # ?view=sessions|geo|devices|features|vendors (22.5)
        from app.api.routes_admin_ext import a_export

        return a_export(view=view, days=days, a=a, db=db)
    from app.security.spreadsheet import csv_text  # W8: formula-injection safe

    cols = ["at", "user_id", "actor_type", "name", "method", "path", "status", "country", "city", "ip_trunc", "os", "device", "browser", "latency_ms"]
    rows = ([getattr(e, c) for c in cols] for e in db.scalars(select(UsageEvent).order_by(UsageEvent.at.desc()).limit(50000)))
    return StreamingResponse(iter([csv_text(cols, rows)]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=usage.csv"})


# ------------------------------------------------------------------ health + maintenance
@api.get("/health", response_model=None)
def health(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.conductor.workflow import STEP_LOG

    hour = now() - timedelta(hours=1)
    ev = list(db.scalars(select(UsageEvent).where(UsageEvent.at >= hour)))
    lat = sorted(e.latency_ms for e in ev)
    return {
        "database": "ok",
        "storage": __import__("app.storage", fromlist=["storage"]).storage().health(),
        "requests_last_hour": len(ev),
        "error_rate": round(sum(e.status >= 500 for e in ev) / len(ev), 4) if ev else 0.0,
        "p95_latency_ms": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "failed_runs": [
            {"id": r.id, "agent": r.agent, "subject": r.subject_key, "at": r.started_at}
            for r in db.scalars(select(AgentRun).where(AgentRun.status == "failed").limit(50))
        ],
        "recent_conductor_steps": STEP_LOG[-20:],
    }


@api.get("/config/export", response_model=None)
def config_export(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    return {r.key: r.value for r in db.scalars(select(ConfigEntry))}


class ConfigImportIn(RootModel[dict[str, Any]]):
    """W8: a schema'd body (a JSON object of key -> value); each value is still checked by runtime_config.validate."""


@api.post("/config/import", response_model=None)
def config_import(payload: ConfigImportIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, int]:
    body = payload.root
    errors = {}
    for k, v in body.items():
        try:
            runtime_config.validate(k, v)
        except runtime_config.ConfigError as e:
            errors[k] = str(e)
    if errors:
        raise HTTPException(422, {"errors": errors})
    for k, v in body.items():
        runtime_config.set_value(db, k, v, _actor(a, request), reason="config import")
    db.commit()
    return {"imported": len(body)}


@api.post("/cache/flush", response_model=None)
def flush(request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, bool]:
    runtime_config.reset_cache()
    db.add(AuditLog(actor=_actor(a, request), action="cache.flush", target="runtime_config", before=None, after=None))  # W8
    db.commit()
    return {"flushed": True}


@api.post("/rotate-url", response_model=None)
def rotate(request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    tok = secrets.token_urlsafe(32)
    STATE.full_hash = hashlib.sha256(tok.encode()).hexdigest()
    STATE.generation += 1  # every admin session ends
    db.add(AuditLog(actor=_actor(a, request), action="url.rotate", target="admin_url", before=None, after="rotated"))
    db.commit()
    (REPO_ROOT / "data" / "admin_url.txt").write_text(f"/{PREFIX}/{tok}\n")
    return {"new_url": f"/{PREFIX}/{tok}", "note": "Shown once. All admin sessions have ended."}


# ------------------------------------------------------------------ content strings (per language)
@api.get("/content/strings", response_model=None)
def content_strings(lang: str = "ta", a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from app.api.routes_agents import _I18N_DIR
    from app.models import ContentString

    en = json.loads((_I18N_DIR / "en.json").read_text(encoding="utf-8"))
    built = json.loads((_I18N_DIR / f"{lang}.json").read_text(encoding="utf-8")) if (_I18N_DIR / f"{lang}.json").exists() else {}
    over = {r.key: r.text for r in db.scalars(select(ContentString).where(ContentString.language == lang))}
    return [{"key": k, "english": k, "default": built.get(k, k), "override": over.get(k)} for k in en]


class StringIn(BaseModel):
    key: str
    lang: str
    text: str | None  # None = reset to built-in default


@api.put("/content/strings", response_model=None)
def put_string(body: StringIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str | None]:
    from app.conductor import events
    from app.models import ContentString

    if body.lang not in ("en", "ta", "hi"):
        raise HTTPException(422, "Language must be en, ta or hi.")
    row = db.scalar(select(ContentString).where(ContentString.key == body.key, ContentString.language == body.lang))
    before = row.text if row else None
    if body.text is None:
        if row:
            db.delete(row)
    else:
        if row is None:
            row = ContentString(key=body.key, language=body.lang, text=body.text)
            db.add(row)
        row.text, row.updated_by, row.updated_at = body.text, _actor(a, request), now()
    db.add(AuditLog(actor=_actor(a, request), action="content.edit", target=f"{body.lang}:{body.key}", before=before, after=body.text))
    db.commit()
    events.publish("config.changed", {"keys": [f"i18n.{body.lang}"]})
    return {"key": body.key, "lang": body.lang, "text": body.text}


# ------------------------------------------------------------------ templates
TEMPLATE_NAMES = ["invite_v1", "reminder_v1", "receipt_v1", "clarification_v1", "alert_v1", "alert_sms_v1"]


@api.get("/templates", response_model=None)
def templates(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Sequence[Any]]]:
    return [
        {
            "name": n,
            "subject": runtime_config.get(db, f"templates.{n}.subject"),
            "body": runtime_config.get(db, f"templates.{n}.body"),
            "variables": sorted(runtime_config._TV[n]),
        }
        for n in TEMPLATE_NAMES
    ]


class TemplateIn(BaseModel):
    subject: str | None = None
    body: str


@api.post("/templates/{name}/preview", response_model=None)
def preview_template(name: str, body: TemplateIn, a: Admin = Depends(admin)) -> dict[str, str]:
    if name not in TEMPLATE_NAMES:
        raise HTTPException(404, "Template not found.")
    for part, val in (("subject", body.subject), ("body", body.body)):
        if val is not None and f"templates.{name}.{part}" in runtime_config.REGISTRY:
            try:
                runtime_config.validate(f"templates.{name}.{part}", val)
            except runtime_config.ConfigError as e:
                raise HTTPException(422, str(e)) from e
    return {"subject": (body.subject or "").format(**runtime_config.SAMPLE), "body": body.body.format(**runtime_config.SAMPLE)}


class TestSendIn(BaseModel):
    to: str


@api.post("/templates/{name}/test", response_model=None)
def test_template(name: str, body: TestSendIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.notify import service as notify

    if name not in TEMPLATE_NAMES:
        raise HTTPException(404, "Template not found.")
    subj, text = runtime_config.render_template(db, name, runtime_config.SAMPLE)
    db.add(
        AuditLog(actor=_actor(a, request), action="template.test_send", target=name, before=None, after={"to": f"***{body.to[-4:]}"})
    )  # W8: audited, recipient masked
    db.commit()
    if "@" in body.to:
        return notify.send_email(body.to, "[TEST] " + subj, text)
    return notify.send_sms(body.to, "[TEST] " + text)


# ------------------------------------------------------------------ announcements
class AnnIn(BaseModel):
    text: str
    tone: str = "info"
    project_id: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    active: bool = True


@api.get("/announcements", response_model=None)
def list_ann(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[Any, Any]]:
    from app.models import Announcement

    return [{c.name: getattr(x, c.name) for c in Announcement.__table__.columns} for x in db.scalars(select(Announcement))]


@api.post("/announcements", response_model=None)
def create_ann(body: AnnIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    from app.conductor import events
    from app.models import Announcement

    if body.tone not in ("info", "warning", "critical"):
        raise HTTPException(422, "Tone must be info, warning or critical.")
    if body.starts_at and body.ends_at and body.ends_at <= body.starts_at:
        raise HTTPException(422, "End must be after start.")
    x = Announcement(**body.model_dump())
    db.add(x)
    db.add(AuditLog(actor=_actor(a, request), action="announcement.create", target=body.text[:80], before=None, after=body.model_dump(mode="json")))
    db.commit()
    events.publish("config.changed", {"keys": ["announcements"]})
    return {"id": x.id}


@api.patch("/announcements/{aid}", response_model=None)
def patch_ann(aid: str, body: AnnIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    from app.conductor import events
    from app.models import Announcement

    x = db.get(Announcement, aid) or (_ for _ in ()).throw(HTTPException(404, "Not found."))
    for k, v in body.model_dump().items():
        setattr(x, k, v)
    db.add(AuditLog(actor=_actor(a, request), action="announcement.edit", target=aid, before=None, after=body.model_dump(mode="json")))
    db.commit()
    events.publish("config.changed", {"keys": ["announcements"]})
    return {"id": aid}


@api.delete("/announcements/{aid}", response_model=None)
def delete_ann(aid: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    from app.conductor import events
    from app.models import Announcement

    x = db.get(Announcement, aid)
    if x:
        db.delete(x)
        db.add(AuditLog(actor=_actor(a, request), action="announcement.delete", target=aid, before=x.text, after=None))
        db.commit()
    events.publish("config.changed", {"keys": ["announcements"]})
    return {"deleted": aid}


# ------------------------------------------------------------------ places (geo points, lanes)
@api.get("/places", response_model=None)
def places(a: Admin = Depends(admin)) -> dict[str, Any]:
    from app.config import load_yaml

    return {"geo_points": load_yaml("geo_points.yaml")["points"], "lanes": load_yaml("lanes.yaml")["lanes"]}


# ------------------------------------------------------------------ live now + people
@api.get("/analytics/live", response_model=None)
def live(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    since = now() - timedelta(minutes=5)
    last: dict[str, Any] = {}
    for e in db.scalars(select(UsageEvent).where(UsageEvent.at >= since, UsageEvent.user_id.is_not(None)).order_by(UsageEvent.at)):
        if e.user_id:
            last[e.user_id] = e
    out = []
    for uid, e in last.items():
        u = db.get(User, uid)
        out.append(
            {
                "user": u.name if u else uid,
                "email": u.email if u else None,
                "path": e.path,
                "city": e.city,
                "country": e.country,
                "os": e.os,
                "device": e.device,
                "browser": e.browser,
                "at": e.at,
            }
        )
    return out


@api.get("/analytics/people", response_model=None)
def people(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    agg: dict[str, Any] = {}
    for e in db.scalars(select(UsageEvent).where(UsageEvent.user_id.is_not(None))):
        r = agg.setdefault(
            str(e.user_id), {"requests": 0, "last_seen": e.at, "paths": defaultdict(int), "city": e.city, "device": e.device, "browser": e.browser}
        )
        r["requests"] += 1
        r["paths"][e.path] += 1
        if e.at >= r["last_seen"]:
            r["last_seen"], r["city"], r["device"], r["browser"] = e.at, e.city, e.device, e.browser
    out = []
    for uid, r in agg.items():
        u = db.get(User, uid)
        out.append(
            {
                "id": uid,
                "name": u.name if u else uid,
                "email": u.email if u else None,
                "requests": r["requests"],
                "last_seen": r["last_seen"],
                "city": r["city"],
                "device": r["device"],
                "browser": r["browser"],
                "top_paths": [p for p, _ in sorted(r["paths"].items(), key=lambda x: -x[1])[:3]],
            }
        )
    return sorted(out, key=lambda x: x["last_seen"], reverse=True)


@api.get("/analytics/people/{uid}", response_model=None)
def person_timeline(uid: str, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, int | datetime | str | None]]:
    return [
        {"at": e.at, "name": e.name, "method": e.method, "path": e.path, "status": e.status, "city": e.city, "device": e.device}
        for e in db.scalars(select(UsageEvent).where(UsageEvent.user_id == uid).order_by(UsageEvent.at.desc()).limit(300))
    ]


@api.get("/jobs/failed", response_model=None)
def failed_jobs(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    from app.models import OutboxEvent

    return [
        {
            "id": e.id,
            "event": e.event,
            "project_id": e.project_id,
            "attempts": e.attempts,
            "error": (e.error or "").splitlines()[0],
            "at": e.created_at,
        }
        for e in db.scalars(select(OutboxEvent).where(OutboxEvent.status == "failed"))
    ]


@api.post("/jobs/{event_id}/retry", response_model=None)
def retry_job(event_id: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str | Any]:
    from app.conductor.outbox import process
    from app.models import OutboxEvent

    e = db.get(OutboxEvent, event_id) or (_ for _ in ()).throw(HTTPException(404, "Not found."))
    e.status, e.attempts = "pending", 0
    db.flush()
    st = process(db, e.id)
    db.add(AuditLog(actor=_actor(a, request), action="job.retry", target=f"{e.event}:{e.id}", before="failed", after=st))
    db.commit()
    return {"id": e.id, "status": st}


from app.api import routes_admin_ext  # noqa: E402,F401  remaining 22.7 routes, registered on `api`
from app.api import routes_admin_insights  # noqa: E402,F401  console page at /admin/, AI page and sign-in log
from app.api import routes_admin_dashboard  # noqa: E402,F401  the Overview dashboard call
from app.api import routes_admin_ai  # noqa: E402,F401  AI by activity, credit left, Gmail set-up
from app.api import routes_admin_access  # noqa: E402,F401  add or remove admins from the console
from app.api import routes_admin_observe  # noqa: E402,F401  Visitors, AI questions and the live System status board
from app.api import routes_admin_pages  # noqa: E402,F401  console lists paged in the database (10 a page)
