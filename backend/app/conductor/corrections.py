"""USER_CORRECTION (spec 8.4): apply a stored correction where it is an input, mark the corrected run stale and re-run
the agents downstream of it."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentRun,
    Correction,
    Item,
    Package,
    PassportEvent,
    Project,
)

CORRECTABLE_ITEM_FIELDS = {
    "required_on_site",
    "total_float_days",
    "quoted_lead_time_weeks",
    "category",
    "rating_class",
    "manufacturer_region",
    "ship_mode",
    "origin_city",
    "origin_country",
    "name",
}


LEAD_TIME_FIELDS = {"quoted_lead_time_weeks", "category", "rating_class", "manufacturer_region"}


def stale_runs(db: Session, project_id: str) -> set[str]:
    """Runs whose output a user corrected (the correction makes them stale; newer runs replace them)."""
    from app.models import Correction

    ids = {c.run_id for c in db.scalars(select(Correction).where(Correction.run_id.is_not(None)))}
    return {r for r in ids if r is not None and db.scalar(select(AgentRun.id).where(AgentRun.id == r, AgentRun.project_id == project_id))}


def on_user_correction(db: Session, project: Project, payload: dict[str, Any]) -> dict[str, Any]:
    """USER_CORRECTION: the correction row is already stored; apply it where it is an input (item fields),
    stamp the passport, mark the corrected run stale and re-run the agents downstream of it."""
    c = db.get(Correction, payload["correction_id"])
    if c is None:
        return {"rerun": []}
    run = db.get(AgentRun, c.run_id) if c.run_id else None
    item, pkg = _apply_and_locate(db, project, c, run)
    _stamp_correction(db, project, c, run, item, pkg)
    rerun = _rerun_downstream(db, project, c, run, item, pkg)
    wf.durable_step(db, project, "USER_CORRECTION", "rerun " + (",".join(rerun) or "none"), correction_id=c.id)
    return {"rerun": rerun}


def _apply_and_locate(db: Session, project: Project, c: Correction, run: AgentRun | None) -> tuple[Item | None, Package | None]:
    """Write an item-field correction onto the item; return the item and package the correction is about."""
    item: Item | None = None
    pkg: Package | None = None
    if c.object_table == "items":
        item = db.get(Item, c.object_id)
        if item is not None and c.field in CORRECTABLE_ITEM_FIELDS:
            val: Any = c.new_value
            if c.field == "required_on_site" and isinstance(val, str):
                val = date.fromisoformat(val)
            setattr(item, c.field, val)
            db.flush()
    if run is not None and item is None and run.subject_key and run.subject_key.startswith("item:"):
        item = db.scalar(select(Item).where(Item.project_id == project.id, Item.code == run.subject_key[5:]))
    if run is not None and run.subject_key and run.subject_key.startswith("package:"):
        pkg = db.scalar(select(Package).where(Package.project_id == project.id, Package.code == run.subject_key[8:]))
    return item, pkg


def _stamp_correction(db: Session, project: Project, c: Correction, run: AgentRun | None, item: Item | None,
                      pkg: Package | None) -> None:
    """Passport stamp for the correction (and the stale earlier result)."""
    db.add(
        PassportEvent(
            project_id=project.id,
            item_id=item.id if item else None,
            package_id=pkg.id if pkg else None,
            agent="US",
            event_type="user_correction",
            confidence=1.0,
            status="ok",
            run_id=c.run_id if run else None,
            summary=f"Correction to {c.object_table}.{c.field}: {c.old_value!r} -> {c.new_value!r}"
            + (f" ({c.comment})" if c.comment else "")
            + ("; earlier result marked stale" if run else ""),
        )
    )
    db.flush()


def _rerun_downstream(db: Session, project: Project, c: Correction, run: AgentRun | None, item: Item | None,
                      pkg: Package | None) -> list[str]:
    """Re-run the agents downstream of the corrected input; returns the agent codes that ran."""
    rerun: list[str] = []
    agent = (run.agent[:2] if run else None) or ("A5" if c.field in LEAD_TIME_FIELDS else "A7" if item else None)
    if item is not None and (agent in ("A4", "A5") or c.field in LEAD_TIME_FIELDS):
        if wf.on_lead_time_needed(db, project, item):
            rerun += ["A5", "A7"]
    elif item is not None and agent in ("A7", "A8") or (item is not None and c.object_table == "items"):
        if wf.on_risk_needed(db, project, item):
            rerun.append("A7")
    elif pkg is not None and agent in ("A2", "A3"):
        if wf.run_a3(db, project, pkg):
            rerun.append("A3")
    return rerun


from app.conductor import workflow as wf  # noqa: E402 - at the end so either module can be imported first
