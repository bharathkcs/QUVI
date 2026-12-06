"""Admin console: the console page at /admin/, the AI page (settings with their source, the AI call log, AI-assisted
decisions) and the sign-in log (where and on what device people sign in). Registered on the routers of routes_admin
(imported at its end). Every endpoint is admin-only, paged and built from parameterised SQLAlchemy queries (no N+1)."""
from __future__ import annotations

from app.models import ConfigEntry

from collections.abc import Iterable, Sequence
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app import runtime_config
from app.api.admin_session import Admin, _admin_from_user, _console_page, _log_access, _record_admin_session, admin, not_found
from app.api.routes_admin import api, router
from app.db import get_session
from app.deps import optional_user
from app.models import AgentRun, Decision, DecisionInput, LlmCall, Project, SecretRow, SignInEvent, User, now

CONSOLE_PATH = "/admin/"
MAX_PAGE_SIZE = 200
EXPORT_LIMIT = 50000
PROVIDER_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "AZURE_OPENAI_API_KEY")
AGENT_NAMES = {"A1": "Intake", "A2": "Vendor trust", "A3": "Bid leveling", "A4": "Submittal check", "A5": "Lead time",
               "A6": "Global watch", "A7": "Delivery risk", "A8": "Alternatives", "ASK": "Ask"}
STATUSES = ("ok", "failed", "blocked", "cached")


# ------------------------------------------------------------------ the console page
@router.get("/admin", include_in_schema=False, response_model=None)
@router.get("/admin/", include_in_schema=False, response_model=None)
def console_page(request: Request, user: User | None = Depends(optional_user), db: Session = Depends(get_session)) -> HTMLResponse:
    """The one console address: a signed-in user whose email is in ADMIN_EMAILS / ADMIN_VIEW_EMAILS; 404 for everyone else."""
    found = _admin_from_user(user)
    if found is None:
        return not_found()
    _log_access(db, request, "ok")
    _record_admin_session(db, request, found.name, found.read_only)
    return _console_page()


def redirect_to_console() -> RedirectResponse:
    return RedirectResponse(CONSOLE_PATH, status_code=307)


# ------------------------------------------------------------------ shared helpers
def _page_args(page: int, page_size: int) -> tuple[int, int]:
    size = max(1, min(page_size, MAX_PAGE_SIZE))
    return max(1, page), size


def _paged(db: Session, stmt: Any, page: int, page_size: int) -> tuple[int, list[Any]]:
    page, size = _page_args(page, page_size)
    total = int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
    return total, list(db.execute(stmt.offset((page - 1) * size).limit(size)).all())


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _csv(name: str, header: Sequence[str], rows: Iterable[Iterable[object]]) -> StreamingResponse:
    from app.security.spreadsheet import csv_text  # formula-injection safe

    return StreamingResponse(iter([csv_text(header, rows)]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={name}.csv", "Cache-Control": "no-store"})


def agent_label(agent: str | None, purpose: str | None = None) -> str:
    """Plain agent name from a run's agent code (A3, A3.leveling …) or a prompt name (a3.extract_clauses, ask.answer)."""
    for raw in (agent, purpose):
        code = (raw or "").split(".", 1)[0].split("_", 1)[0].upper()
        if code in AGENT_NAMES:
            return AGENT_NAMES[code]
    return "Other"


# ------------------------------------------------------------------ AI settings (with where each value comes from)
def _source(db: Session, key: str, env_name: str) -> str:
    if runtime_config.is_locked(key):
        return "environment (locked)"
    if db.get(ConfigEntry, key) is not None and runtime_config.get(db, key) not in (None, "", 0, 0.0):
        return "console"
    return "environment" if runtime_config.env_value(env_name) else "default"


def _roles(db: Session) -> list[dict[str, Any]]:
    from app.config import get_settings
    from app.llm import registry
    from app.llm import router as llm

    out = []
    for role in registry.ROLES:
        override = str(runtime_config.get(db, f"ai.model.{role}") or "")
        env = str(getattr(get_settings(), f"llm_model_{role.lower()}", "") or "")
        out.append({"role": role, "effective": override or env, "environment": env, "override": override,
                    "source": _source(db, f"ai.model.{role}", f"LLM_MODEL_{role}"), "available": llm.available(role)})
    return out


def _keys(db: Session) -> list[dict[str, str]]:
    """Present or missing only: never a value, never its last characters."""
    stored = set(db.scalars(select(SecretRow.name).where(SecretRow.name.in_(PROVIDER_KEYS))))
    return [{"name": k, "state": "present" if runtime_config.env_value(k) or k in stored else "missing",
             "where": "environment" if runtime_config.env_value(k) else "console secret" if k in stored else ""} for k in PROVIDER_KEYS]


def _usage_by_model(db: Session) -> list[dict[str, Any]]:
    start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = db.execute(select(LlmCall.model, func.count(), func.coalesce(func.sum(LlmCall.tokens_in), 0),
                             func.coalesce(func.sum(LlmCall.tokens_out), 0), func.coalesce(func.sum(LlmCall.cost_usd), 0.0))
                      .where(LlmCall.created_at >= start).group_by(LlmCall.model).order_by(func.count().desc()).limit(50)).all()
    return [{"model": m, "calls": int(n), "tokens_in": int(ti), "tokens_out": int(to), "cost_usd": round(float(c), 4)} for m, n, ti, to, c in rows]


@api.get("/ai/overview", response_model=None)
def ai_overview(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.config import get_settings
    from app.llm import router as llm

    fb_override = str(runtime_config.get(db, "ai.fallback_model") or "")
    return {
        "mode": {"effective": llm.mode(), "source": _source(db, "ai.mode", "LLM_MODE"), "locked": runtime_config.is_locked("ai.mode"),
                 "options": ["off", "cloud", "local", "hybrid"]},
        "roles": _roles(db),
        "fallback": {"effective": fb_override or get_settings().llm_fallback_model, "override": fb_override,
                     "environment": get_settings().llm_fallback_model, "source": _source(db, "ai.fallback_model", "LLM_FALLBACK_MODEL")},
        "budget": {"cap_usd": llm.budget_cap(), "spent_usd_month": round(llm.month_to_date_cost(), 4), "state": llm.budget_state(),
                   "source": _source(db, "ai.monthly_budget_usd", "LLM_MONTHLY_BUDGET_USD")},
        "keys": _keys(db),
        "usage_this_month": _usage_by_model(db),
    }


# ------------------------------------------------------------------ AI call log
def _status_expr() -> Any:
    blocked = or_(LlmCall.error.ilike("%blocked%"), LlmCall.error.ilike("%budget%"))
    return case((LlmCall.cache_hit.is_(True), "cached"), (LlmCall.response_ok.is_(True), "ok"), (blocked, "blocked"), else_="failed")


def _calls_stmt(q: str | None, model: str | None, role: str | None, status: str | None, date_from: date | None,
                date_to: date | None) -> Select[Any]:
    run, proj = aliased(AgentRun), aliased(Project)
    st = _status_expr().label("status")
    stmt = (select(LlmCall, st, User.email, proj.name, run.agent)
            .outerjoin(run, run.id == LlmCall.run_id).outerjoin(User, User.id == LlmCall.user_id)
            .outerjoin(proj, proj.id == func.coalesce(LlmCall.project_id, run.project_id)))
    if q:
        pat = _like(q.strip())
        stmt = stmt.where(or_(LlmCall.purpose.ilike(pat, escape="\\"), LlmCall.model.ilike(pat, escape="\\"),
                              LlmCall.error.ilike(pat, escape="\\"), User.email.ilike(pat, escape="\\"), proj.name.ilike(pat, escape="\\")))
    if model:
        stmt = stmt.where(LlmCall.model == model)
    if role:
        stmt = stmt.where(LlmCall.role == role.upper())
    if status in STATUSES:
        stmt = stmt.where(_status_expr() == status)
    if date_from:
        stmt = stmt.where(LlmCall.created_at >= _day_start(date_from))
    if date_to:
        stmt = stmt.where(LlmCall.created_at < _day_start(date_to) + timedelta(days=1))
    return stmt.order_by(LlmCall.created_at.desc())


def _call_row(r: Any) -> dict[str, Any]:
    c, status, email, project, agent = r
    return {"id": c.id, "at": c.created_at, "user": email or ("system" if not c.user_id else c.user_id), "project": project,
            "agent": agent_label(agent, c.purpose), "purpose": c.purpose, "prompt_version": c.prompt_version, "role": c.role,
            "model": c.model, "tokens_in": c.tokens_in, "tokens_out": c.tokens_out, "cached_tokens": c.cached_tokens,
            "cost_usd": round(c.cost_usd or 0.0, 6), "latency_ms": c.latency_ms, "status": status,
            "error": (c.error or "").splitlines()[0][:300] if c.error else None}


CallFilters = dict[str, Any]


def _call_filters(q: str | None = Query(None, max_length=120), model: str | None = Query(None, max_length=120),
                  role: str | None = Query(None, max_length=12), status: str | None = Query(None, max_length=10),
                  date_from: date | None = None, date_to: date | None = None) -> CallFilters:
    return {"q": q, "model": model, "role": role, "status": status, "date_from": date_from, "date_to": date_to}


@api.get("/ai/calls", response_model=None)
def ai_calls(page: int = 1, page_size: int = 25, f: CallFilters = Depends(_call_filters), a: Admin = Depends(admin),
             db: Session = Depends(get_session)) -> dict[str, Any]:
    total, rows = _paged(db, _calls_stmt(**f), page, page_size)
    models = list(db.scalars(select(LlmCall.model).distinct().order_by(LlmCall.model).limit(100)))
    return {"total": total, "page": _page_args(page, page_size)[0], "page_size": _page_args(page, page_size)[1],
            "items": [_call_row(r) for r in rows], "models": models, "statuses": list(STATUSES)}


@api.get("/ai/calls/export", response_model=None)
def ai_calls_export(f: CallFilters = Depends(_call_filters), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> StreamingResponse:
    cols = ["at", "user", "project", "agent", "purpose", "role", "model", "tokens_in", "tokens_out", "cost_usd", "latency_ms", "status", "error"]
    rows = (_call_row(r) for r in db.execute(_calls_stmt(**f).limit(EXPORT_LIMIT)).all())
    return _csv("ai-calls", cols, ([d[c] for c in cols] for d in rows))


# ------------------------------------------------------------------ AI-assisted decisions
def _latest_inputs(db: Session, ids: list[str]) -> dict[str, DecisionInput]:
    out: dict[str, DecisionInput] = {}
    for di in db.scalars(select(DecisionInput).where(DecisionInput.decision_id.in_(ids)).order_by(DecisionInput.created_at)):
        out[di.decision_id] = di
    return out


def _decision_row(d: Decision, project: str | None, di: DecisionInput | None) -> dict[str, Any]:
    subj = d.subject or {}
    what = subj.get("package_code") or subj.get("summary") or subj.get("item_code") or ""
    return {"id": d.id, "at": d.decided_at or d.created_at, "project": project, "type": d.decision_type, "subject": str(what)[:200],
            "recommended": subj.get("recommended"), "status": d.status, "chosen": d.chosen, "decided_by": d.decided_by,
            "reason": (d.reason or "")[:300] or None, "basis": di.decided_by if di else None,
            "model_version": d.model_version or (di.model_version if di else None), "rules_version": d.rules_version}


@api.get("/ai/decisions", response_model=None)
def ai_decisions(page: int = 1, page_size: int = 25, status: str | None = Query(None, max_length=20),
                 q: str | None = Query(None, max_length=120), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    stmt = select(Decision, Project.name).outerjoin(Project, Project.id == Decision.project_id)
    if status:
        stmt = stmt.where(Decision.status == status)
    if q:
        pat = _like(q.strip())
        stmt = stmt.where(or_(Decision.decision_type.ilike(pat, escape="\\"), Decision.chosen.ilike(pat, escape="\\"),
                              Decision.decided_by.ilike(pat, escape="\\"), Project.name.ilike(pat, escape="\\")))
    total, rows = _paged(db, stmt.order_by(Decision.created_at.desc()), page, page_size)
    inputs = _latest_inputs(db, [d.id for d, _ in rows])
    return {"total": total, "page": _page_args(page, page_size)[0], "page_size": _page_args(page, page_size)[1],
            "items": [_decision_row(d, name, inputs.get(d.id)) for d, name in rows]}


# ------------------------------------------------------------------ sign-ins (where and on what device)
def _sign_in_stmt(days: int, q: str | None, device: str | None, os_: str | None, country: str | None) -> Any:
    since = now() - timedelta(days=max(1, min(days, 3650)))
    stmt = select(SignInEvent, User.email, User.name).outerjoin(User, User.id == SignInEvent.user_id).where(SignInEvent.at >= since)
    if q:
        pat = _like(q.strip())
        stmt = stmt.where(or_(User.email.ilike(pat, escape="\\"), User.name.ilike(pat, escape="\\"), SignInEvent.city.ilike(pat, escape="\\"),
                              SignInEvent.region.ilike(pat, escape="\\"), SignInEvent.country.ilike(pat, escape="\\")))
    for col, val in ((SignInEvent.device, device), (SignInEvent.os, os_), (SignInEvent.country, country)):
        if val:
            stmt = stmt.where(col == val)
    return stmt.order_by(SignInEvent.at.desc())


def _sign_in_row(r: Any) -> dict[str, Any]:
    e, email, name = r
    return {"id": e.id, "at": e.at, "user": email or e.user_id, "name": name, "method": e.method, "city": e.city or "Unknown",
            "region": e.region or "Unknown", "country": e.country or "Unknown", "device": e.device, "os": e.os, "browser": e.browser,
            "ip": e.ip_trunc}


def _sign_in_counts(db: Session, days: int) -> dict[str, dict[str, int]]:
    since = now() - timedelta(days=max(1, min(days, 3650)))
    out: dict[str, dict[str, int]] = {}
    for key, col in (("device", SignInEvent.device), ("os", SignInEvent.os), ("browser", SignInEvent.browser), ("country", SignInEvent.country)):
        rows = db.execute(select(col, func.count()).where(SignInEvent.at >= since).group_by(col).order_by(func.count().desc()).limit(20)).all()
        out[key] = {str(v or "Unknown"): int(n) for v, n in rows}
    return out


SignInFilters = dict[str, Any]


def _sign_in_filters(days: int = 30, q: str | None = Query(None, max_length=120), device: str | None = Query(None, max_length=20),
                     os: str | None = Query(None, max_length=40), country: str | None = Query(None, max_length=60)) -> SignInFilters:
    return {"days": days, "q": q, "device": device, "os_": os, "country": country}


@api.get("/analytics/sign-ins", response_model=None)
def sign_ins(page: int = 1, page_size: int = 25, f: SignInFilters = Depends(_sign_in_filters), a: Admin = Depends(admin),
             db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.analytics import geo_status

    total, rows = _paged(db, _sign_in_stmt(**f), page, page_size)
    return {"total": total, "page": _page_args(page, page_size)[0], "page_size": _page_args(page, page_size)[1],
            "items": [_sign_in_row(r) for r in rows], "counts": _sign_in_counts(db, f["days"]), "geoip": geo_status()}


@api.get("/analytics/sign-ins/export", response_model=None)
def sign_ins_export(f: SignInFilters = Depends(_sign_in_filters), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> StreamingResponse:
    cols = ["at", "user", "method", "city", "region", "country", "device", "os", "browser", "ip"]
    rows = (_sign_in_row(r) for r in db.execute(_sign_in_stmt(**f).limit(EXPORT_LIMIT)).all())
    return _csv("sign-ins", cols, ([d[c] for c in cols] for d in rows))
