"""Global Watch handlers (spec 8.4 WATCH_POLL): poll the news providers, record per-source health, store events and alerts."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import runtime_config
from app.agents.a6_global_watch.agent import GlobalWatchAgent, points
from app.agents.a6_global_watch.providers import DemoFeedProvider
from app.agents.base import Envelope
from app.conductor import events
from app.conductor.outbox import emit
from app.models import (
    Alert,
    Item,
    Package,
    Project,
    SettingRow,
    User,
    WatchEventRow,
    now,
)
from app.notify import service as notify


def watch_items(db: Session, project: Project) -> list[dict[str, Any]]:
    pkgs = {k.id: k.code for k in db.scalars(select(Package).where(Package.project_id == project.id))}
    return [{"code": i.code, "route": i.route or [], "plant_city": i.origin_city, "package": pkgs.get(i.package_id) if i.package_id else None}
            for i in db.scalars(select(Item).where(Item.project_id == project.id))]


SOURCE_HEALTH_KEY = "watch.source_health"


def safe_error(e: Exception) -> str:
    """Exception class plus a short message with URLs (and any query-string credentials) removed."""
    msg = re.sub(r"\w+://\S+", "<url>", str(e))
    return f"{type(e).__name__}: {msg[:120]}".strip()


def record_source_health(db: Session, provider: str, error: str | None) -> None:
    """Per-source health for the Alerts page: last success, last error and the failure streak."""
    row = wf._marker(db, "global", None, SOURCE_HEALTH_KEY)
    data = dict(row.value or {}) if isinstance(row.value, dict) else {}
    prev = data.get(provider, {})
    stamp = now().isoformat()
    data[provider] = ({**prev, "ok": True, "last_ok_at": stamp, "consecutive_failures": 0} if error is None
                      else {**prev, "ok": False, "last_error": error, "last_error_at": stamp,
                            "consecutive_failures": int(prev.get("consecutive_failures", 0)) + 1})
    row.value, row.updated_at = data, now()
    db.flush()


def source_health(db: Session) -> list[dict[str, Any]]:
    row = db.scalar(select(SettingRow).where(SettingRow.scope == "global", SettingRow.scope_id.is_(None), SettingRow.key == SOURCE_HEALTH_KEY))
    data = row.value if row is not None and isinstance(row.value, dict) else {}
    return [{"provider": k, **v} for k, v in sorted(data.items())]


def _fetch_articles(db: Session, providers: list[Any], aliases: list[str],
                    since: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every provider's articles; a failing feed is logged, recorded in source health and reported, never fatal."""
    arts: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for pr in providers:
        try:
            arts += pr.fetch(aliases, since)
            record_source_health(db, pr.name, None)
        except Exception as exc:                                     # a failing feed must not stop the watch, nor be silent
            wf.log.warning("watch provider %s failed: %s", pr.name, exc)         # full detail stays in server logs
            wf._step("WATCH_POLL", pr.name, f"error: {type(exc).__name__}")
            failures.append({"provider": pr.name, "error": safe_error(exc)})
            record_source_health(db, pr.name, failures[-1]["error"])
    return arts, failures


def _upsert_event(db: Session, e: dict[str, Any]) -> bool:
    """Store a world event (shared by all projects, inserted race-safely). Returns whether it was already resolved."""
    row = db.scalar(select(WatchEventRow).where(WatchEventRow.group_id == e["group_id"]))
    was_resolved = row is not None and row.status == "resolved"
    if row is None:  # world events are shared by all projects: insert race-safely
        try:
            with db.begin_nested():
                row = WatchEventRow(
                    group_id=e["group_id"],
                    location=e["location"],
                    category=e["category"],
                    severity_final=e["severity_final"],
                    status=e["status"],
                    data=e,
                )
                db.add(row)
        except IntegrityError:
            row = db.scalar(select(WatchEventRow).where(WatchEventRow.group_id == e["group_id"]))
    if row is not None:
        row.severity_final, row.status, row.data = e["severity_final"], e["status"], e
    db.flush()
    return was_resolved


def _apply_event(db: Session, project: Project, e: dict[str, Any], owner: User | None, dedup_h: int) -> None:
    """Store the event, clear alerts it resolves, then raise a de-duplicated alert and queue A7 for affected items."""
    was_resolved = _upsert_event(db, e)
    if e["status"] == "resolved" and not was_resolved:
        for al in db.scalars(select(Alert).where(Alert.group_id == e["group_id"], Alert.status != "resolved")):
            al.status = "resolved"
            if owner:
                notify.send_email(owner.email, f"All clear: {e['location']}", f"{e['message']} Status: resolved.")
    if not e["alert_channels"] or e["status"] == "resolved":
        return
    recent = db.scalar(
        select(Alert).where(Alert.group_id == e["group_id"], Alert.project_id == project.id, Alert.severity >= e["severity_final"])
    )
    if recent and recent.created_at.replace(tzinfo=timezone.utc) > now() - timedelta(hours=dedup_h):
        return
    _raise_alert(db, project, e, owner)


def _raise_alert(db: Session, project: Project, e: dict[str, Any], owner: User | None) -> None:
    """Alert row, SSE event, owner notifications by channel and severity, WATCH_EVENT_CONFIRMED per affected item."""
    al = Alert(
        project_id=project.id,
        group_id=e["group_id"],
        severity=e["severity_final"],
        message=e["message"],
        channels=e["alert_channels"],
        affected_items=e["affected_items"],
    )
    db.add(al)
    db.flush()
    events.publish("alert.created", {"project_id": project.id, "subject": e["group_id"], "summary": e["message"]})
    if owner:
        chans = set(owner.notify_channels or ["dashboard", "email"]) | ({"email", "sms"} if e["severity_final"] >= 8 else set())
        vals = {"severity": e["severity_final"], "location": e["location"], "message": e["message"]}
        if "email" in e["alert_channels"] and "email" in chans:
            notify.send_email(owner.email, *runtime_config.render_template(db, "alert_v1", vals))
        sms_text = runtime_config.render_template(db, "alert_sms_v1", vals)[1]
        if "sms" in e["alert_channels"] and owner.phone and runtime_config.get(db, "features.sms"):
            notify.send_sms(owner.phone, sms_text)
        if "voice" in e["alert_channels"] and owner.phone and runtime_config.get(db, "features.voice"):
            notify.place_call(owner.phone, sms_text)
    for code in e["affected_items"]:  # WATCH_EVENT_CONFIRMED -> A7
        it = db.scalar(select(Item).where(Item.project_id == project.id, Item.code == code))
        if it:
            emit(db, "WATCH_EVENT_CONFIRMED", project, item_id=it.id, group_id=e["group_id"])


def on_watch_poll(db: Session, project: Project, providers: list[Any] | None = None, trigger: str = "event") -> Envelope | None:
    if not wf.allowed(db, "A6", trigger != "user", project) or not runtime_config.get(db, "features.global_watch"):
        return None
    providers = providers or [DemoFeedProvider()]
    items = watch_items(db, project)
    wanted = {p for it in items for p in it["route"]} | {it["plant_city"] for it in items if it["plant_city"]}
    aliases = [a for p in points() if p["name"] in wanted for a in p["aliases"]]
    since = now() - timedelta(hours=24)
    arts, failures = _fetch_articles(db, providers, aliases, since)
    a7 = {it["code"]: wf.latest_run(db, project.id, "A7", f"item:{it['code']}") for it in items}       # A6-07 "why" chain
    delays = {c: r.envelope.get("result", {}).get("expected_delay_days") for c, r in a7.items() if r is not None and r.envelope}
    env = GlobalWatchAgent().run(arts, items, delay_caused={c: d for c, d in delays.items() if d is not None})
    if isinstance(env.result, dict):
        env.result["provider_failures"] = failures
        env.result["providers_checked"] = [pr.name for pr in providers]
        if failures:
            failed = ", ".join(f["provider"] for f in failures)
            env.summary += f" Warning: {len(failures)} of {len(providers)} news source(s) failed ({failed}); results may be incomplete."
    wf.record(db, project, env, "watch", "watch_polled", trigger)
    owner = db.get(User, project.created_by)
    dedup_h = int(runtime_config.get(db, "alerts.dedup_hours"))
    for e in env.result["events"]:
        _apply_event(db, project, e, owner, dedup_h)
    db.flush()
    return env


from app.conductor import workflow as wf  # noqa: E402 - at the end so either module can be imported first
