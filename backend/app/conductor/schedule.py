"""Scheduled conductor work (spec 8.4 beat): the per-minute tick, the daily risk refresh, retention purge and the weekly digest (UJ-15)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conductor.outbox import emit
from app.models import (
    AgentRun,
    Alert,
    Decision,
    Item,
    Package,
    Project,
    SettingRow,
    User,
    now,
)


def tick(db: Session, at: datetime | None = None) -> dict[str, Any]:
    """Called every minute by the scheduler: deadlines, and the daily risk refresh."""
    at = at or now()
    done: dict[str, Any] = {"unsealed": [], "risk_refreshed": 0}
    for pkg in db.scalars(select(Package).where(Package.status == "open", Package.deadline.is_not(None))):
        if pkg.deadline is None:  # excluded by the query; narrows the type
            continue
        dl = pkg.deadline if pkg.deadline.tzinfo else pkg.deadline.replace(tzinfo=timezone.utc)
        if dl <= at:
            proj = db.get(Project, pkg.project_id)
            if proj is None:  # project deleted under an open package: nothing to notify
                continue
            pkg.status = "closing"  # claimed: not picked up twice
            emit(db, "BID_DEADLINE_PASSED", proj, package_id=pkg.id)
            done["unsealed"].append(pkg.code)
    db.commit()
    from app.conductor.outbox import sweep

    done["swept"] = sweep(db)
    return done


def purge_retention(db: Session) -> int:
    """NFR-06 / 22.5: delete analytics older than ANALYTICS_RETENTION_DAYS (default 180)."""
    import os

    from app.models import SignInEvent, UsageEvent

    cutoff = now() - timedelta(days=int(os.getenv("ANALYTICS_RETENTION_DAYS", "180")))
    n = db.query(UsageEvent).filter(UsageEvent.at < cutoff).delete()
    n += db.query(SignInEvent).filter(SignInEvent.at < cutoff).delete()
    db.commit()
    return n


def _marker(db: Session, scope: str, scope_id: str | None, key: str) -> SettingRow:
    row = db.scalar(select(SettingRow).where(SettingRow.scope == scope, SettingRow.scope_id == scope_id, SettingRow.key == key))
    if row is None:
        row = SettingRow(scope=scope, scope_id=scope_id, key=key, value=None)
        db.add(row)
        db.flush()
    return row


def _local(at: datetime, tz: str | None) -> datetime:
    try:
        return at.astimezone(ZoneInfo(tz or "Asia/Kolkata"))
    except (ZoneInfoNotFoundError, ValueError, TypeError):  # unknown, malformed or non-string project time zone
        return at.astimezone(ZoneInfo("Asia/Kolkata"))


def daily_tick(db: Session, at: datetime | None = None) -> int:
    """DAILY_TICK (06:00 local): A7 for all open items. Runs at most once per local date, so the in-process
    scheduler and Celery beat can both call it safely."""
    at = at or now()
    day = _local(at, get_settings_tz()).date().isoformat()
    mark = _marker(db, "global", None, "conductor.daily_tick")
    if mark.value == day:
        return 0
    mark.value, mark.updated_at = day, now()
    db.commit()
    purge_retention(db)
    from app.conductor.reminders import queue_certificate_reminders

    queue_certificate_reminders(db)  # A2-01: expiring certificates -> outbox
    n = 0
    for it in db.scalars(select(Item).where(Item.status == "open", Item.required_on_site.is_not(None))):
        proj = db.get(Project, it.project_id)
        if proj is not None and wf.on_risk_needed(db, proj, it):
            n += 1
    db.commit()
    return n


def get_settings_tz() -> str:
    from app.config import get_settings

    return get_settings().timezone


def weekly_digest(db: Session, project: Project, at: datetime | None = None) -> tuple[str, str]:
    """What changed since last week, what needs the user, top 5 risks. Plain words (principle 5)."""
    at = at or now()
    since = at - timedelta(days=7)
    runs = list(db.scalars(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.started_at >= since)))
    pending = list(db.scalars(select(Decision).where(Decision.project_id == project.id, Decision.status == "pending")))
    alerts = list(db.scalars(select(Alert).where(Alert.project_id == project.id, Alert.created_at >= since)))
    items = list(db.scalars(select(Item).where(Item.project_id == project.id)))
    risks = []
    for it in items:
        r = wf.latest_run(db, project.id, "A7", f"item:{it.code}")
        if r and r.envelope and r.envelope.get("status") == "ok":
            res = r.envelope["result"]
            risks.append((res.get("rank_score", res["p_late"]), it, res["p_late"]))
    risks.sort(key=lambda x: -x[0])
    on_track = sum(1 for _, _, p in risks if p < 0.2)
    lines = [f"Weekly summary for {project.name}", "", "What changed since last week:"]
    by_agent: dict[str, int] = {}
    for r in runs:
        by_agent[r.agent] = by_agent.get(r.agent, 0) + 1
    lines += [f"- {a.split('_', 1)[-1].replace('_', ' ')}: {n} update(s)" for a, n in sorted(by_agent.items())] or ["- No changes."]
    if alerts:
        lines.append(f"- {len(alerts)} new alert(s) from Global Watch.")
    lines += ["", f"Needs you ({len(pending)}):"]
    lines += [f"- {(d.subject or {}).get('summary') or d.decision_type}" for d in pending[:10]] or ["- Nothing is waiting for you."]
    lines += ["", "Top risks:"]
    lines += [f"- {it.code} {it.name}: {round(p * 100)}% chance of being late" for _, it, p in risks[:5]] or ["- No risk results yet."]
    lines += ["", f"{on_track} item(s) on track."]
    return f"QUVI weekly summary: {project.name}", "\n".join(lines)


def maybe_send_digests(db: Session, at: datetime | None = None, force: bool = False) -> int:
    """Monday 08:00 in each project's time zone; once per ISO week per project."""
    from app.notify import service as notify_service

    at = at or now()
    n = 0
    for p in db.scalars(select(Project).where(Project.archived.is_(False))):
        local = _local(at, p.timezone)
        if not force and not (local.weekday() == 0 and local.hour == 8):
            continue
        week = f"{local.isocalendar().year}-W{local.isocalendar().week:02d}"
        mark = _marker(db, "project", p.id, "digest.last_week")
        if mark.value == week:
            continue
        owner = db.get(User, p.created_by)
        if owner is None or owner.status != "active":
            continue
        subj, body = weekly_digest(db, p, at)
        notify_service.send_email(owner.email, subj, body)
        mark.value, mark.updated_at = week, now()
        n += 1
    db.commit()
    return n


from app.conductor import workflow as wf  # noqa: E402 - at the end so either module can be imported first
