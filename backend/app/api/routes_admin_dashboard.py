"""Admin console dashboard: one read-only call that gathers the numbers behind the Overview page (KPIs, per-day series,
answer outcomes, trust-gate results, per-agent status, system health, alerts and recent activity). Admin-only and
view-token safe (GET). Registered on the admin router by routes_admin (imported at its end)."""
from __future__ import annotations

import os
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.api.admin_session import Admin, admin
from app.api.routes_admin import api
from app.api.routes_admin_insights import AGENT_NAMES
from app.db import get_session
from app.models import AgentRun, Alert, AskMessage, AuditLog, Decision, Item, LlmCall, OutboxEvent, Project, UsageEvent, User, WatchEventRow, now

BUDGET_WARN = 0.8
STALE_WATCH_H = 48
STALE_OUTBOX_H = 1
# which agent a pending decision waits on (plain names, shown to the owner)
DECISION_AGENT = {"award": "A3", "open_early": "A3", "email_match": "A1", "deviation": "A4"}


def _days(n: int) -> list[date]:
    today = now().date()
    return [today - timedelta(days=i) for i in range(n - 1, -1, -1)]


def _per_day(db: Session, col: Any, since: datetime, *extra: Any) -> list[Any]:
    """Rows of (day, *extra) from the window; the day is bucketed in the database."""
    d = func.date(col)
    return list(db.execute(select(d, *extra).where(col >= since).group_by(d)).all())


def _failed_count() -> Any:
    return func.coalesce(func.sum(case((AgentRun.status == "failed", 1), else_=0)), 0)


def _by_day(rows: list[Any], days: list[date], width: int) -> list[list[float]]:
    got = {str(r[0]): [float(x or 0) for x in r[1:1 + width]] for r in rows}
    return [got.get(d.isoformat(), [0.0] * width) for d in days]


def _series(db: Session, days: list[date]) -> dict[str, Any]:
    since = datetime.combine(days[0], datetime.min.time(), tzinfo=now().tzinfo)
    runs = _per_day(db, AgentRun.started_at, since, func.count(), _failed_count())
    llm = _per_day(db, LlmCall.created_at, since, func.coalesce(func.sum(LlmCall.cost_usd), 0.0),
                   func.coalesce(func.sum(LlmCall.tokens_in + LlmCall.tokens_out), 0), func.count())
    req = _per_day(db, UsageEvent.at, since, func.count(), func.avg(UsageEvent.latency_ms))
    r, l, q = _by_day(runs, days, 2), _by_day(llm, days, 3), _by_day(req, days, 2)
    return {
        "days": [d.isoformat() for d in days],
        "runs": [int(x[0]) for x in r], "failed_runs": [int(x[1]) for x in r],
        "cost_usd": [round(x[0], 4) for x in l], "tokens": [int(x[1]) for x in l], "llm_calls": [int(x[2]) for x in l],
        "requests": [int(x[0]) for x in q], "avg_ms": [round(x[1]) for x in q],
    }


def _outcome(m: AskMessage) -> str:
    gr = (m.answer or {}).get("grounding_report") or {}
    if m.status == "refused" or str(gr.get("status", "")).endswith("refused"):
        return "refused"
    return {"answered": "verified", "partially_verified": "partial"}.get(m.status or "", "abstained")


def _answers(db: Session, since: datetime) -> dict[str, Any]:
    msgs = list(db.scalars(select(AskMessage).where(AskMessage.created_at >= since).limit(5000)))
    outcomes = Counter(_outcome(m) for m in msgs)
    gate: Counter[str] = Counter()
    for m in msgs:
        gr = (m.answer or {}).get("grounding_report") or {}
        gate["claims_kept"] += int(gr.get("claims_checked") or 0)
        gate["claims_removed"] += int(gr.get("removed") or 0)
        gate["injection_refused"] += gr.get("status") == "injection_refused"
        gate["action_refused"] += gr.get("status") == "action_refused"
        gate["output_refused"] += gr.get("status") == "output_refused"
    return {"questions": len(msgs), "outcomes": {k: outcomes.get(k, 0) for k in ("verified", "partial", "abstained", "refused")},
            "gates": {k: int(gate.get(k, 0)) for k in ("claims_kept", "claims_removed", "injection_refused", "action_refused", "output_refused")}}


def _code_of(agent: str) -> str:
    return agent.split(".", 1)[0].split("_", 1)[0].upper()


def _run_stats(db: Session, since: datetime) -> dict[str, dict[str, Any]]:
    """Runs, failures, summed latency and last start per agent code (run names look like A3_bid_leveling)."""
    out: dict[str, dict[str, Any]] = {}
    for agent, n, failed, lat_sum, last in db.execute(select(
            AgentRun.agent, func.count(), _failed_count(), func.coalesce(func.sum(AgentRun.latency_ms), 0), func.max(AgentRun.started_at)
    ).where(AgentRun.started_at >= since).group_by(AgentRun.agent)):
        s = out.setdefault(_code_of(agent), {"n": 0, "failed": 0, "lat": 0, "last": None})
        s["n"] += int(n)
        s["failed"] += int(failed or 0)
        s["lat"] += int(lat_sum or 0)
        s["last"] = max([x for x in (s["last"], last) if x is not None], default=None)
    return out


def _ask_stats(db: Session, since: datetime) -> dict[str, Any]:
    n, bad, last = db.execute(select(func.count(), func.coalesce(func.sum(case((AskMessage.status == "abstained", 1), else_=0)), 0),
                                     func.max(AskMessage.created_at)).where(AskMessage.created_at >= since)).one()
    lat = db.scalar(select(func.avg(LlmCall.latency_ms)).where(LlmCall.created_at >= since, LlmCall.purpose.like("ask%")))
    return {"n": int(n), "failed": int(bad), "lat": (lat or 0) * int(n), "last": last}


def _agent_rows(db: Session, since: datetime) -> list[dict[str, Any]]:
    stats = _run_stats(db, since)
    stats["ASK"] = _ask_stats(db, since)
    pending = Counter(DECISION_AGENT.get(t, "A3") for (t,) in db.execute(select(Decision.decision_type).where(Decision.status == "pending")))
    rows: list[dict[str, Any]] = []
    for code, name in AGENT_NAMES.items():
        s = stats.get(code) or {"n": 0, "failed": 0, "lat": 0, "last": None}
        n = s["n"]
        rows.append({"code": code, "name": name, "mode": runtime_config.agent_mode(db, code) if code in runtime_config.AGENTS else "enabled",
                     "runs": n, "failed": s["failed"], "success_rate": round(1 - s["failed"] / n, 3) if n else None,
                     "avg_latency_ms": round(s["lat"] / n) if n and s["lat"] else None, "last_run": s["last"],
                     "pending_handoffs": pending.get(code, 0)})
    return rows


def _llm_state(db: Session) -> dict[str, Any]:
    from app.llm import registry
    from app.llm import router as llm

    roles = [{"role": r, "available": llm.available(r)} for r in registry.ROLES]
    mode = llm.mode()
    reachable = mode != "off" and any(r["available"] for r in roles)
    return {"mode": mode, "reachable": reachable, "fallback_extractive": not reachable, "roles": roles,
            "model_in_use": str(runtime_config.get(db, "ai.model.REASONING") or os.getenv("LLM_MODEL_REASONING", "")) or None,
            "budget_cap_usd": llm.budget_cap(), "spent_usd_month": round(llm.month_to_date_cost(), 4), "budget_state": llm.budget_state()}


def _health(db: Session, llm_state: dict[str, Any]) -> dict[str, Any]:
    from app import storage
    from app.conductor.workflow import STEP_LOG

    outbox = Counter(s for (s,) in db.execute(select(OutboxEvent.status)).all())
    oldest = db.scalar(select(func.min(OutboxEvent.created_at)).where(OutboxEvent.status == "pending"))
    last_watch = db.scalar(select(func.max(WatchEventRow.created_at)))
    try:
        store: Any = storage.storage().health()
    except (OSError, RuntimeError, ValueError) as e:  # a broken store is shown as a warning, not a failed page
        store = f"error: {type(e).__name__}"
    return {"database": "ok", "storage": store, "scheduler": "on" if os.getenv("SCHEDULER", "on") == "on" else "off",
            "last_conductor_step": STEP_LOG[-1]["at"] if STEP_LOG else None,
            "outbox": {"pending": outbox.get("pending", 0), "failed": outbox.get("failed", 0), "done": outbox.get("done", 0),
                         "oldest_pending": oldest},
            "last_watch_event": last_watch, "llm": llm_state}


def _age_h(ts: datetime | None) -> float | None:
    if ts is None:
        return None
    ref = ts if ts.tzinfo else ts.replace(tzinfo=now().tzinfo)
    return (now() - ref).total_seconds() / 3600


def _alert(level: str, title: str, hint: str, page: str) -> dict[str, str]:
    return {"level": level, "title": title, "hint": hint, "page": page}


def _alerts(h: dict[str, Any], failed_today: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    llm_s, ob = h["llm"], h["outbox"]
    if ob["failed"]:
        out.append(_alert("bad", f"{ob['failed']} failed background job(s)", "Open System health, then retry them.", "health"))
    age = _age_h(ob["oldest_pending"])
    if age is not None and age > STALE_OUTBOX_H:
        out.append(_alert("warn", f"Jobs waiting for {age:.0f} h", "The scheduler may be off or stuck.", "health"))
    cap, spent = llm_s["budget_cap_usd"], llm_s["spent_usd_month"]
    if cap and spent >= BUDGET_WARN * cap:
        out.append(_alert("bad" if llm_s["budget_state"] == "exhausted" else "warn", "AI budget is nearly used up",
                          f"${spent:.2f} of ${cap:.2f} this month.", "ai"))
    if llm_s["fallback_extractive"]:
        out.append(_alert("warn", "AI is off or has no key: answers use plain extraction", "Set the model key or the AI mode.", "ai"))
    stale = _age_h(h["last_watch_event"])
    if stale is not None and stale > STALE_WATCH_H:
        out.append(_alert("warn", f"Global watch data is {stale / 24:.0f} days old", "No new disruption events were stored.", "agents"))
    if failed_today:
        out.append(_alert("bad", f"{failed_today} agent run(s) failed today", "See the agent table below.", "agents"))
    if h["scheduler"] == "off":
        out.append(_alert("warn", "Scheduler is off on this server", "Timed jobs only run if a worker is running them.", "health"))
    return out


def _kpis(db: Session, series: dict[str, Any], llm_s: dict[str, Any]) -> dict[str, Any]:
    day = now() - timedelta(days=1)
    avg_ms = db.scalar(select(func.avg(UsageEvent.latency_ms)).where(UsageEvent.at >= day))

    def count(stmt: Any) -> int:
        return int(db.scalar(stmt) or 0)

    return {
        "projects": count(select(func.count()).select_from(Project).where(Project.archived.is_(False))),
        "items": count(select(func.count()).select_from(Item)),
        "users": count(select(func.count()).select_from(User)),
        "active_users_today": count(select(func.count()).select_from(User).where(User.last_seen_at >= day)),
        "runs_today": series["runs"][-1], "failed_runs_today": series["failed_runs"][-1],
        "open_alerts": count(select(func.count()).select_from(Alert).where(Alert.status == "open")),
        "pending_decisions": count(select(func.count()).select_from(Decision).where(Decision.status == "pending")),
        "cost_month_usd": llm_s["spent_usd_month"], "budget_usd": llm_s["budget_cap_usd"], "budget_state": llm_s["budget_state"],
        "avg_response_ms": round(avg_ms) if avg_ms else None,
    }


def _recent(db: Session, n: int = 12) -> list[dict[str, Any]]:
    return [{"id": r.id, "at": r.at, "actor": r.actor, "action": r.action, "target": r.target}
            for r in db.scalars(select(AuditLog).order_by(AuditLog.at.desc()).limit(n))]


@api.get("/dashboard", response_model=None)
def dashboard(days: int = Query(14, ge=7, le=60), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    window = _days(days)
    since = now() - timedelta(days=days)
    series = _series(db, window)
    llm_s = _llm_state(db)
    health = _health(db, llm_s)
    kpis = _kpis(db, series, llm_s)
    return {"generated_at": now(), "days": days, "kpis": kpis, "series": series, "answers": _answers(db, since),
            "agents": _agent_rows(db, since), "health": health, "alerts": _alerts(health, kpis["failed_runs_today"]),
            "activity": _recent(db)}
