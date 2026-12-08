"""Console lists paged in the database (10 a page by default): the activity log, console access, accounts, projects,
people, failed jobs and visits. Every list here grows without bound in production, so each call counts the matches
and reads one page with OFFSET/LIMIT; nothing loads a whole table. Shape: {total, page, page_size, items}."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.admin_session import Admin, admin
from app.api.routes_admin import api
from app.db import get_session
from app.models import AdminAccess, AnalyticsSession, AuditLog, OutboxEvent, Project, SignInEvent, UsageEvent, User, now

DEFAULT_SIZE = 10
MAX_SIZE = 200


def _args(page: int, size: int) -> tuple[int, int]:
    return max(1, page), max(1, min(size, MAX_SIZE))


def _page(db: Session, stmt: Any, page: int, size: int) -> tuple[int, int, int, list[Any]]:
    page, size = _args(page, size)
    total = int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
    return total, page, size, list(db.execute(stmt.offset((page - 1) * size).limit(size)).all())


def _out(total: int, page: int, size: int, items: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"total": total, "page": page, "page_size": size, "items": items, **extra}


def _like(q: str) -> str:
    return f"%{q.strip().lower()}%"


Q = Query(None, max_length=120)


@api.get("/pages/audit", response_model=None)
def audit_page(page: int = 1, page_size: int = DEFAULT_SIZE, q: str | None = Q, a: Admin = Depends(admin),
               db: Session = Depends(get_session)) -> dict[str, Any]:
    stmt = select(AuditLog)
    if q:
        stmt = stmt.where(or_(func.lower(AuditLog.actor).like(_like(q)), func.lower(AuditLog.action).like(_like(q)),
                              func.lower(AuditLog.target).like(_like(q))))
    total, p, s, rows = _page(db, stmt.order_by(AuditLog.at.desc()), page, page_size)
    return _out(total, p, s, [{"id": l.id, "actor": l.actor, "action": l.action, "target": l.target, "before": l.before, "after": l.after,
                               "reverted_by": l.reverted_by, "at": l.at} for (l,) in rows])


@api.get("/pages/access-log", response_model=None)
def access_page(page: int = 1, page_size: int = DEFAULT_SIZE, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    total, p, s, rows = _page(db, select(AdminAccess).order_by(AdminAccess.at.desc()), page, page_size)
    return _out(total, p, s, [{"path": r.path_redacted, "outcome": r.outcome, "ip": r.ip_trunc, "os": r.os, "browser": r.browser, "at": r.at}
                              for (r,) in rows])


USER_SORT = {"name": User.name, "email": User.email, "joined": User.created_at, "seen": User.last_seen_at}


@api.get("/pages/users", response_model=None)
def users_page(page: int = 1, page_size: int = DEFAULT_SIZE, q: str | None = Q, status: str | None = Query(None, max_length=10),
               sort: str = Query("joined", max_length=10), desc: bool = True, a: Admin = Depends(admin),
               db: Session = Depends(get_session)) -> dict[str, Any]:
    stmt = select(User)
    if q:
        stmt = stmt.where(or_(func.lower(User.email).like(_like(q)), func.lower(User.name).like(_like(q))))
    if status:
        stmt = stmt.where(User.status == status)
    col = USER_SORT.get(sort, User.created_at)
    total, p, s, rows = _page(db, stmt.order_by(col.desc() if desc else col.asc()), page, page_size)
    ids = [u.id for (u,) in rows]
    counts = {uid: (n, last) for uid, n, last in db.execute(select(SignInEvent.user_id, func.count(SignInEvent.id), func.max(SignInEvent.at))
                                                            .where(SignInEvent.user_id.in_(ids)).group_by(SignInEvent.user_id)).all()} if ids else {}
    by_status = dict(db.execute(select(User.status, func.count()).group_by(User.status)).all())
    week = int(db.scalar(select(func.count()).select_from(User).where(User.created_at >= now() - timedelta(days=7))) or 0)
    return _out(total, p, s, [{"id": u.id, "name": u.name, "email": u.email, "status": u.status, "last_seen_at": u.last_seen_at,
                               "created_at": u.created_at, "sign_ins": counts.get(u.id, (0, None))[0], "last_sign_in": counts.get(u.id, (0, None))[1]}
                              for (u,) in rows],
                totals={"all": sum(by_status.values()), "active": by_status.get("active", 0), "blocked": by_status.get("blocked", 0), "new_7d": week})


@api.get("/pages/projects", response_model=None)
def projects_page(page: int = 1, page_size: int = DEFAULT_SIZE, q: str | None = Q, status: str | None = Query(None, max_length=10),
                  a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    stmt = select(Project, User.email).join(User, User.id == Project.created_by, isouter=True)
    if q:
        stmt = stmt.where(or_(func.lower(Project.name).like(_like(q)), func.lower(User.email).like(_like(q))))
    if status in ("active", "archived"):
        stmt = stmt.where(Project.archived.is_(status == "archived"))
    total, p, s, rows = _page(db, stmt.order_by(Project.created_at.desc()), page, page_size)
    return _out(total, p, s, [{"id": pr.id, "name": pr.name, "owner": email, "archived": pr.archived, "is_demo": pr.is_demo,
                               "created_at": pr.created_at} for pr, email in rows])


@api.get("/pages/people", response_model=None)
def people_page(page: int = 1, page_size: int = DEFAULT_SIZE, q: str | None = Q, a: Admin = Depends(admin),
                db: Session = Depends(get_session)) -> dict[str, Any]:
    """Signed-in people by last activity, aggregated in SQL (requests, last seen); the busiest pages per person on this page only."""
    agg = (select(UsageEvent.user_id.label("uid"), func.count().label("requests"), func.max(UsageEvent.at).label("last_seen"))
           .where(UsageEvent.user_id.is_not(None)).group_by(UsageEvent.user_id).subquery())
    stmt = select(agg.c.uid, agg.c.requests, agg.c.last_seen, User.name, User.email).join(User, User.id == agg.c.uid, isouter=True)
    if q:
        stmt = stmt.where(or_(func.lower(User.email).like(_like(q)), func.lower(User.name).like(_like(q))))
    total, p, s, rows = _page(db, stmt.order_by(agg.c.last_seen.desc()), page, page_size)
    items = []
    for uid, requests, last_seen, name, email in rows:
        last = db.execute(select(UsageEvent.city, UsageEvent.country, UsageEvent.device, UsageEvent.browser, UsageEvent.os)
                          .where(UsageEvent.user_id == uid).order_by(UsageEvent.at.desc()).limit(1)).first()
        top = [path for path, _ in db.execute(select(UsageEvent.path, func.count()).where(UsageEvent.user_id == uid)
                                              .group_by(UsageEvent.path).order_by(func.count().desc()).limit(3)).all()]
        items.append({"id": uid, "name": name or uid, "email": email, "requests": requests, "last_seen": last_seen,
                      "city": last.city if last else None, "country": last.country if last else None,
                      "device": last.device if last else None, "browser": last.browser if last else None, "os": last.os if last else None,
                      "top_paths": top})
    return _out(total, p, s, items)


@api.get("/pages/people/{uid}", response_model=None)
def person_page(uid: str, page: int = 1, page_size: int = DEFAULT_SIZE, a: Admin = Depends(admin),
                db: Session = Depends(get_session)) -> dict[str, Any]:
    total, p, s, rows = _page(db, select(UsageEvent).where(UsageEvent.user_id == uid).order_by(UsageEvent.at.desc()), page, page_size)
    return _out(total, p, s, [{"at": e.at, "name": e.name, "method": e.method, "path": e.path, "status": e.status, "city": e.city,
                               "device": e.device} for (e,) in rows])


@api.get("/pages/failed-jobs", response_model=None)
def failed_jobs_page(page: int = 1, page_size: int = DEFAULT_SIZE, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    total, p, s, rows = _page(db, select(OutboxEvent).where(OutboxEvent.status == "failed").order_by(OutboxEvent.created_at.desc()), page, page_size)
    return _out(total, p, s, [{"id": e.id, "event": e.event, "project_id": e.project_id, "attempts": e.attempts,
                               "error": (e.error or "").splitlines()[0] if e.error else "", "at": e.created_at} for (e,) in rows])


@api.get("/pages/visits", response_model=None)
def visits_page(page: int = 1, page_size: int = DEFAULT_SIZE, days: int = Query(30, ge=1, le=365), q: str | None = Q,
                who: str | None = Query(None, max_length=10), a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    stmt = (select(AnalyticsSession, User.email).join(User, User.id == AnalyticsSession.user_id, isouter=True)
            .where(AnalyticsSession.last_seen_at >= now() - timedelta(days=days)))
    if who == "signed_in":
        stmt = stmt.where(AnalyticsSession.user_id.is_not(None))
    elif who == "visitor":
        stmt = stmt.where(AnalyticsSession.user_id.is_(None))
    if q:
        stmt = stmt.where(or_(func.lower(AnalyticsSession.city).like(_like(q)), func.lower(AnalyticsSession.region).like(_like(q)),
                              func.lower(AnalyticsSession.country).like(_like(q)), func.lower(User.email).like(_like(q))))
    total, p, s, rows = _page(db, stmt.order_by(AnalyticsSession.last_seen_at.desc()), page, page_size)
    return _out(total, p, s, [{"id": r.id, "who": email or "Visitor", "signed_in": bool(r.user_id), "last_seen": r.last_seen_at, "city": r.city,
                               "region": r.region, "country": r.country, "device": r.device_type, "os": r.os, "browser": r.browser,
                               "pages": r.pages, "duration_s": r.duration_s, "entry": r.entry_path} for r, email in rows])
