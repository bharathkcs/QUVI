"""Console Visitors, AI questions and the live System status board.

/visitors      where people come from (top cities, states, countries), on what device, and the sign-up funnel.
/ai/questions  what people asked the assistant, with the outcome (paged, searchable).
/system/status every API and service checked live: alive / slow / down, plus sessions, events, errors and the server."""
from __future__ import annotations

import os
import platform
import secrets
import time as _time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import Depends, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.analytics import geo_status
from app.api.admin_session import Admin, admin
from app.api.routes_admin import api
from app.api.routes_admin_dashboard import _health, _llm_state, _outcome
from app.api.routes_admin_insights import _paged, _page_args
from app.db import get_engine, get_session
from app.models import AnalyticsSession, AskMessage, Integration, Project, UsageEvent, User, now

PROBE_HEADER = "x-quvi-probe"          # main.py skips usage logging for these, so the checks never pollute analytics
PROBE_TOKEN = secrets.token_hex(16)    # per process: an outside caller cannot use the header to hide from the usage log
LIVE_MIN = 5                           # "live now" window
ACTIVE_MIN = 30                        # "active sessions" window
SLOW_MS = 1500                         # a probe slower than this is "slow"
DEGRADED_ERR = 0.05                    # 5xx share above this marks an API group degraded
TOP_N = 10
RECENT_N = 50
STARTED = _time.time()

# GET endpoints the status board calls in-process. 2xx-4xx means alive (401 = alive, locked); 5xx, or 404 (the route is gone), is down.
PROBES: list[tuple[str, str]] = [
    ("Liveness", "/healthz"), ("Readiness (database + storage)", "/readyz"), ("App start-up data", "/api/v1/bootstrap"),
    ("Runtime settings", "/api/v1/runtime-config"), ("Translations", "/api/v1/i18n/en"),
    ("Announcements", "/api/v1/announcements/active"), ("Sign-in API", "/api/v1/auth/session"), ("Accounts API", "/api/v1/me"),
    ("Projects API", "/api/v1/projects"), ("Welcome page data", "/api/v1/public/welcome"),
]
FUNNEL_CLICK = ("cta_signup", "cta_demo")


def _aware(ts: datetime | None) -> datetime | None:
    return None if ts is None else ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _top(counter: Counter[Any], n: int = TOP_N) -> list[dict[str, Any]]:
    return [{"name": k, "n": v} for k, v in counter.most_common(n)]


def _place(*parts: str | None) -> str:
    return ", ".join(p for p in parts if p) or "Unknown"


# ------------------------------------------------------------------ visitors
def _visitor_key(r: AnalyticsSession) -> tuple[Any, ...]:
    return (r.ip_trunc, r.os, r.browser, r.device_type)


def _funnel(db: Session, since: datetime, sessions: list[AnalyticsSession]) -> list[dict[str, Any]]:
    clicked = db.scalar(select(func.count(func.distinct(UsageEvent.ip_trunc + UsageEvent.browser)))
                        .where(UsageEvent.at >= since, UsageEvent.name.in_(FUNNEL_CLICK))) or 0
    signed_up = db.scalar(select(func.count()).select_from(User).where(User.created_at >= since)) or 0
    used = db.scalar(select(func.count(func.distinct(UsageEvent.user_id)))
                     .where(UsageEvent.at >= since, UsageEvent.user_id.is_not(None))) or 0
    asked = db.scalar(select(func.count(func.distinct(AskMessage.user_id))).where(AskMessage.created_at >= since)) or 0
    visited = len({_visitor_key(r) for r in sessions})
    return [{"step": "Visited the site", "n": visited}, {"step": "Clicked sign up or the sample", "n": int(clicked)},
            {"step": "Created an account", "n": int(signed_up)}, {"step": "Used the app", "n": int(used)},
            {"step": "Asked the AI", "n": int(asked)}]


def _visitor_row(r: AnalyticsSession, emails: dict[str, str]) -> dict[str, Any]:
    return {"id": r.id, "who": emails.get(r.user_id or "", "Visitor"), "signed_in": bool(r.user_id), "last_seen": r.last_seen_at,
            "city": r.city, "region": r.region, "country": r.country, "device": r.device_type, "os": r.os, "browser": r.browser,
            "pages": r.pages, "duration_s": r.duration_s, "entry": r.entry_path}


def _per_day(sessions: list[AnalyticsSession], days: int) -> dict[str, list[Any]]:
    first = now().date() - timedelta(days=days - 1)
    span = [first + timedelta(days=i) for i in range(days)]
    seen: dict[date, int] = Counter()
    users: dict[date, set[str]] = defaultdict(set)
    for r in sessions:
        d = (_aware(r.started_at) or now()).date()
        seen[d] += 1
        if r.user_id:
            users[d].add(r.user_id)
    return {"days": [d.isoformat() for d in span], "sessions": [seen.get(d, 0) for d in span],
            "signed_in": [len(users.get(d, ())) for d in span]}


@api.get("/visitors", response_model=None)
def visitors(days: int = Query(30, ge=1, le=365), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    since = now() - timedelta(days=days)
    rows = list(db.scalars(select(AnalyticsSession).where(AnalyticsSession.last_seen_at >= since)
                           .order_by(AnalyticsSession.last_seen_at.desc()).limit(5000)))
    live_cut = now() - timedelta(minutes=LIVE_MIN)
    ids = {r.user_id for r in rows if r.user_id}
    emails = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    durations = [r.duration_s or 0 for r in rows]
    totals = {"sessions": len(rows), "visitors": len({_visitor_key(r) for r in rows}),
              "signed_in": sum(1 for r in rows if r.user_id), "anonymous": sum(1 for r in rows if not r.user_id),
              "live_now": sum(1 for r in rows if (_aware(r.last_seen_at) or since) >= live_cut),
              "new_accounts": int(db.scalar(select(func.count()).select_from(User).where(User.created_at >= since)) or 0),
              "avg_duration_s": round(sum(durations) / len(durations)) if durations else 0,
              "pages_per_session": round(sum(r.pages or 0 for r in rows) / len(rows), 1) if rows else 0}
    return {
        "days": days, "totals": totals, "funnel": _funnel(db, since, rows), "series": _per_day(rows, min(days, 60)),
        "cities": _top(Counter(_place(r.city, r.region, r.country) for r in rows)),
        "states": _top(Counter(_place(r.region, r.country) for r in rows)),
        "countries": _top(Counter(r.country or "Unknown" for r in rows)),
        "devices": _top(Counter(r.device_type or "unknown" for r in rows)), "os": _top(Counter(r.os or "unknown" for r in rows)),
        "browsers": _top(Counter(r.browser or "unknown" for r in rows)),
        "entry_pages": _top(Counter(r.entry_path or "/" for r in rows), 6),
        "recent": [_visitor_row(r, emails) for r in rows[:RECENT_N]], "geoip": geo_status(),
    }


# ------------------------------------------------------------------ AI questions
@api.get("/ai/questions", response_model=None)
def ai_questions(page: int = 1, page_size: int = 25, q: str | None = Query(None, max_length=120), days: int = Query(30, ge=1, le=365),
                 a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    since = now() - timedelta(days=days)
    stmt = (select(AskMessage, User.email, Project.name).join(User, User.id == AskMessage.user_id, isouter=True)
            .join(Project, Project.id == AskMessage.project_id, isouter=True).where(AskMessage.created_at >= since))
    if q:
        stmt = stmt.where(AskMessage.question.ilike(f"%{q.strip()}%") | User.email.ilike(f"%{q.strip()}%"))
    total, rows = _paged(db, stmt.order_by(AskMessage.created_at.desc()), page, page_size)
    all_period = list(db.scalars(select(AskMessage).where(AskMessage.created_at >= since).limit(20000)))
    outcomes = Counter(_outcome(m) for m in all_period)
    askers = Counter(m.user_id for m in all_period)
    p, size = _page_args(page, page_size)
    return {"total": total, "page": p, "page_size": size,
            "summary": {"questions": len(all_period), "people": len(askers), "outcomes": {k: outcomes.get(k, 0) for k in
                                                                                         ("verified", "partial", "abstained", "refused")}},
            "items": [{"id": m.id, "at": m.created_at, "user": email or "unknown", "project": pname, "question": m.question,
                       "outcome": _outcome(m), "confidence": m.confidence} for m, email, pname in rows]}


# ------------------------------------------------------------------ system status
async def _probe(app: Any, label: str, path: str) -> dict[str, Any]:
    t0 = _time.perf_counter()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://probe", timeout=8.0) as c:
            r = await c.get(path, headers={PROBE_HEADER: PROBE_TOKEN})
        ms = int((_time.perf_counter() - t0) * 1000)
        state = "down" if r.status_code >= 500 or r.status_code == 404 else "slow" if ms > SLOW_MS else "up"
        return {"name": label, "path": path, "state": state, "code": r.status_code, "ms": ms}
    except (httpx.HTTPError, OSError, RuntimeError) as e:
        return {"name": label, "path": path, "state": "down", "code": None, "ms": int((_time.perf_counter() - t0) * 1000),
                "error": type(e).__name__}


def _db_ping() -> dict[str, Any]:
    t0 = _time.perf_counter()
    try:
        with get_engine().connect() as c:
            c.execute(text("select 1"))
        return {"state": "up", "ms": int((_time.perf_counter() - t0) * 1000)}
    except SQLAlchemyError as e:  # the database is down or refusing: shown on the board, not a failed page
        return {"state": "down", "ms": None, "error": type(e).__name__}


def _services(db: Session) -> list[dict[str, Any]]:
    llm_s = _llm_state(db)
    h = _health(db, llm_s)
    ob = h["outbox"]
    store = str(h["storage"])
    gmail = Counter(s for (s,) in db.execute(select(Integration.status).where(Integration.provider == "gmail")).all())
    dbp = _db_ping()
    return [
        {"name": "Database", "state": dbp["state"], "detail": f"answered in {dbp['ms']} ms" if dbp["ms"] is not None else dbp.get("error", "")},
        {"name": "File storage", "state": "down" if "error" in store.lower() else "up", "detail": store[:80]},
        {"name": "AI provider", "state": "up" if llm_s["reachable"] else "warn",
         "detail": f"mode {llm_s['mode']}" + ("" if llm_s["reachable"] else ", answers use plain extraction")},
        {"name": "Scheduler", "state": "up" if h["scheduler"] == "on" else "warn", "detail": f"{h['scheduler']} on this server"},
        {"name": "Background jobs", "state": "down" if ob["failed"] else "warn" if ob["pending"] > 20 else "up",
         "detail": f"{ob['pending']} waiting, {ob['failed']} failed, {ob['done']} done"},
        {"name": "Gmail connections", "state": "warn" if gmail.get("error") else "up" if gmail else "idle",
         "detail": f"{sum(gmail.values())} connected, {gmail.get('error', 0)} need reconnecting" if gmail else "nobody connected yet"},
        {"name": "Email sending", "state": "up" if os.getenv("SMTP_HOST") else "idle",
         "detail": "SMTP configured" if os.getenv("SMTP_HOST") else "not configured: messages go to the outbox folder"},
        {"name": "Location lookup", "state": "idle" if "No location" in geo_status() else "up", "detail": geo_status()[:90]},
    ]


def _group(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    return parts[2] if len(parts) > 2 and parts[:2] == ["api", "v1"] else (parts[0] if parts else "/")


def _traffic(db: Session) -> dict[str, Any]:
    day, hour = now() - timedelta(hours=24), now() - timedelta(hours=1)
    ev = list(db.execute(select(UsageEvent.path, UsageEvent.status, UsageEvent.latency_ms, UsageEvent.at, UsageEvent.method)
                         .where(UsageEvent.at >= day).limit(100000)).all())
    api_ev = [e for e in ev if e.method != "BEACON"]
    groups: dict[str, dict[str, Any]] = {}
    for e in api_ev:
        g = groups.setdefault(_group(e.path), {"name": _group(e.path), "requests": 0, "errors": 0, "lat": [], "last": None})
        g["requests"] += 1
        g["errors"] += e.status >= 500
        g["lat"].append(e.latency_ms or 0)
        g["last"] = max(filter(None, [g["last"], _aware(e.at)]))
    rows = []
    for g in sorted(groups.values(), key=lambda x: -x["requests"]):
        lat = sorted(g.pop("lat"))
        rate = g["errors"] / g["requests"]
        g.update(p95_ms=lat[int(0.95 * (len(lat) - 1))], error_rate=round(rate, 4),
                 state="down" if rate >= 0.5 else "warn" if rate > DEGRADED_ERR else "up")
        rows.append(g)
    buckets = [0] * 12                                   # requests per 5 minutes over the last hour
    errors_h = 0
    for e in api_ev:
        at = _aware(e.at)
        if at and at >= hour:
            buckets[min(11, int((at - hour).total_seconds() // 300))] += 1
            errors_h += e.status >= 500
    recent_errors = [{"at": e.at, "path": e.path, "status": e.status} for e in sorted(
        (e for e in api_ev if e.status >= 500), key=lambda e: _aware(e.at) or day, reverse=True)[:20]]
    return {"groups": rows[:30], "per_5min": buckets, "requests_hour": sum(buckets), "errors_hour": errors_h,
            "requests_day": len(api_ev), "events_day": len(ev) - len(api_ev),
            "events_hour": sum(1 for e in ev if e.method == "BEACON" and (_aware(e.at) or day) >= hour), "recent_errors": recent_errors}


def _server() -> dict[str, Any]:
    out: dict[str, Any] = {"uptime_s": int(_time.time() - STARTED), "python": platform.python_version(), "platform": platform.system()}
    try:
        import psutil

        proc = psutil.Process()
        out.update(cpu_pct=psutil.cpu_percent(interval=None), mem_pct=psutil.virtual_memory().percent,
                   rss_mb=round(proc.memory_info().rss / 2**20), disk_pct=psutil.disk_usage(os.getcwd()).percent, threads=proc.num_threads())
    except (ImportError, OSError):
        pass
    return out


def _status_sync(db: Session) -> dict[str, Any]:
    live, active = now() - timedelta(minutes=LIVE_MIN), now() - timedelta(minutes=ACTIVE_MIN)
    sessions = {"live_now": int(db.scalar(select(func.count()).select_from(AnalyticsSession).where(AnalyticsSession.last_seen_at >= live)) or 0),
                "active_30m": int(db.scalar(select(func.count()).select_from(AnalyticsSession).where(AnalyticsSession.last_seen_at >= active)) or 0),
                "users_online": int(db.scalar(select(func.count()).select_from(User).where(User.last_seen_at >= live)) or 0)}
    return {"services": _services(db), "traffic": _traffic(db), "sessions": sessions, "server": _server()}


@api.get("/system/status", response_model=None)
async def system_status(request: Request, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    probes = [await _probe(request.app, label, path) for label, path in PROBES]
    body = await run_in_threadpool(_status_sync, db)
    states = [p["state"] for p in probes] + [s["state"] for s in body["services"] if s["name"] in ("Database", "File storage")]
    any_down = any(s["state"] == "down" for s in body["services"])
    overall = "down" if "down" in states else "degraded" if ("slow" in states or any_down) else "operational"
    return {"generated_at": now(), "overall": overall, "apis": probes, **body}
