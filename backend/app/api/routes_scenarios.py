"""User-created alerts and what-if scenarios for one project.

A person can record a situation the feeds did not catch (a port strike they heard about, a supplier fire, a customs hold)
or try a what-if ("what if the Suez route adds 20 days?"). Each one becomes a normal project alert (it shows in the alert
list, the bell and the home page, and can be marked handled or snoozed like any other) plus a detail record.

Scoping: custom scenarios never touch the shared world-event table (`watch_events`), which Global watch and Delivery risk
read for every project; a scenario typed into one project must not change another project's results. The details live
in `settings` rows with scope `scenario` and scope_id = project id (key = alert id), read only by this module.

The impact on each affected item is an estimate from its latest Delivery risk result: the P10/P50/P90 arrival dates are
shifted by the extra days and compared with the required-on-site date. It is labelled as an estimate and does not
overwrite the saved risk result.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.conductor import events
from app.db import get_session
from app.deps import current_user
from app.models import Alert, Item, Project, SettingRow, User
from app.models.base import new_id

router = APIRouter(prefix="/api/v1")

SCOPE = "scenario"
GROUP_PREFIX = "custom:"
MAX_ITEMS = 50


class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["alert", "what_if"] = "alert"
    title: str = Field(min_length=3, max_length=140)
    description: str = Field(default="", max_length=1000)
    location: str = Field(default="", max_length=120)
    category: Literal["port", "weather", "conflict", "strike", "customs", "supplier", "transport", "other"] = "other"
    severity: int = Field(ge=1, le=10)
    extra_days: int = Field(default=0, ge=0, le=365)
    affected_items: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    notes: str = Field(default="", max_length=1000)

    @field_validator("affected_items")
    @classmethod
    def _unique_codes(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for code in v:
            c = code.strip()
            if not c or len(c) > 60:
                raise ValueError("Each item code must be 1-60 characters.")
            if c not in out:
                out.append(c)
        return out


def _shift(d: str | None, days: int) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(d[:10]) + timedelta(days=days)
    except ValueError:
        return None


def _p_late(ros: date, p10: date, p50: date, p90: date) -> float:
    """Chance of arriving after `ros`, read off a piecewise-linear CDF through the P10/P50/P90 dates (tails clamped)."""
    pts = [(p10, 0.1), (p50, 0.5), (p90, 0.9)]
    if ros <= p10:
        return 0.95 if ros < p10 - timedelta(days=30) else 0.9
    if ros >= p90:
        return 0.02 if ros > p90 + timedelta(days=30) else 0.1
    for (a, fa), (b, fb) in zip(pts, pts[1:], strict=False):
        if a <= ros <= b:
            span = max((b - a).days, 1)
            return round(1 - (fa + (fb - fa) * (ros - a).days / span), 3)
    return 0.5


def _item_impact(db: Session, project: Project, it: Item, extra: int) -> dict[str, Any]:
    from app.conductor import workflow as wf

    run = wf.latest_run(db, project.id, "A7", f"item:{it.code}")
    res = (run.envelope or {}).get("result", {}) if run is not None else {}
    arr = res.get("arrival") or {}
    out: dict[str, Any] = {"code": it.code, "name": it.name, "required_on_site": it.required_on_site.isoformat() if it.required_on_site else None,
                           "p_late_now": res.get("p_late"), "arrival_p50_now": arr.get("p50"), "estimated": False}
    p10, p50, p90 = (_shift(arr.get(k), extra) for k in ("p10", "p50", "p90"))
    if not (p10 and p50 and p90):
        out["note"] = "No delivery estimate yet for this item, so the impact cannot be worked out."
        return out
    out.update({"arrival_p50_after": p50.isoformat(), "estimated": True})
    if it.required_on_site:
        now_p = res.get("p_late")
        est = _p_late(it.required_on_site, p10, p50, p90)
        out["p_late_after"] = max(est, float(now_p)) if isinstance(now_p, int | float) else est  # a delay never lowers the risk
        out["days_late_p50_after"] = max(0, (p50 - it.required_on_site).days)
    return out


def _detail_row(db: Session, project_id: str, alert_id: str) -> SettingRow | None:
    return db.scalar(select(SettingRow).where(SettingRow.scope == SCOPE, SettingRow.scope_id == project_id, SettingRow.key == alert_id))


def _message(body: ScenarioIn) -> str:
    where = f" at {body.location}" if body.location else ""
    extra = f" Expected extra {body.extra_days} days." if body.extra_days else ""
    items = f" Affects {', '.join(body.affected_items)}." if body.affected_items else ""
    prefix = "What-if" if body.kind == "what_if" else "Reported by your team"
    return f"{prefix}: {body.title}{where}.{items}{extra}"


def _out(db: Session, a: Alert, detail: dict[str, Any] | None) -> dict[str, Any]:
    return {"id": a.id, "severity": a.severity, "message": a.message, "channels": a.channels, "affected_items": a.affected_items,
            "status": a.status, "snooze_until": a.snooze_until, "created_at": a.created_at, "origin": "custom", "scenario": detail}


def _own_custom(db: Session, user: User, aid: str) -> tuple[Alert, Project]:
    a = db.get(Alert, aid)
    if a is None or not a.group_id.startswith(GROUP_PREFIX):
        raise HTTPException(404, "Custom alert not found.")
    return a, own_project(db, user, a.project_id)


@router.post("/projects/{project_id}/alerts/custom", status_code=201, response_model=None)
def create_custom(project_id: str, body: ScenarioIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    items = {it.code: it for it in db.scalars(select(Item).where(Item.project_id == p.id))}
    unknown = [c for c in body.affected_items if c not in items]
    if unknown:
        raise HTTPException(422, f"These items are not in this project: {', '.join(unknown)}.")
    aid = new_id()
    al = Alert(id=aid, project_id=p.id, group_id=f"{GROUP_PREFIX}{aid}", severity=body.severity, message=_message(body),
               channels=["dashboard"], affected_items=body.affected_items)
    db.add(al)
    impact = [_item_impact(db, p, items[c], body.extra_days) for c in body.affected_items]
    detail = body.model_dump() | {"created_by": user.name or user.email, "created_by_id": user.id, "impact": impact}
    db.add(SettingRow(scope=SCOPE, scope_id=p.id, key=aid, value=detail))
    db.commit()
    events.publish("alert.created", {"project_id": p.id, "subject": al.group_id, "summary": al.message})
    return _out(db, al, detail)


@router.get("/projects/{project_id}/alerts/custom", response_model=None)
def list_custom(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    p = own_project(db, user, project_id)
    q = select(SettingRow).where(SettingRow.scope == SCOPE, SettingRow.scope_id == p.id)
    details: dict[str, dict[str, Any]] = {r.key: r.value for r in db.scalars(q) if isinstance(r.value, dict)}
    rows = db.scalars(select(Alert).where(Alert.project_id == p.id, Alert.group_id.startswith(GROUP_PREFIX)).order_by(Alert.created_at.desc()))
    return [_out(db, a, details.get(a.id)) for a in rows]


@router.delete("/alerts/{aid}/custom", status_code=204, response_model=None)
def delete_custom(aid: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> None:
    a, p = _own_custom(db, user, aid)
    row = _detail_row(db, p.id, a.id)
    if row is not None:
        db.delete(row)
    db.delete(a)
    db.commit()
    events.publish("alert.created", {"project_id": p.id, "subject": a.group_id, "summary": "Custom alert removed."})
