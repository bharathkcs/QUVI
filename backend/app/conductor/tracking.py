"""Delivery tracking (TRACK03 Step 10): set an item's shipped ETA from a shipping notice email or by hand, stamp it on the
item passport (and the audit log for a person), then re-run Delivery risk so the expected arrival and the late chance move."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, Item, PassportEvent, Project


def apply_eta(db: Session, project: Project, item: Item, eta: date, source: str, *, event: str, agent: str,
              tracking: dict[str, Any] | None = None, actor: str | None = None) -> None:
    """`event`: "shipped" (a notice) or "eta_updated" (by hand). Delivery risk re-runs; the caller commits."""
    from app.conductor import workflow
    before = item.shipped_eta.isoformat() if item.shipped_eta else None
    item.shipped_eta, item.eta_source = eta, source[:300]
    if tracking is not None:
        item.tracking = {**(item.tracking or {}), **{k: v for k, v in tracking.items() if v}}
    what = "Shipped" if event == "shipped" else "Expected arrival set"
    db.add(PassportEvent(project_id=project.id, item_id=item.id, agent=agent, event_type=event, confidence=1.0, status="ok",
                         summary=f"{what}: arrives {eta.isoformat()} ({source[:200]})" + (f"; was {before}" if before else "")))
    if actor:
        db.add(AuditLog(actor=actor, action="item.eta", target=f"item:{item.code}", before={"shipped_eta": before},
                        after={"shipped_eta": eta.isoformat(), "source": source[:300]}))
    db.flush()
    workflow.on_risk_needed(db, project, item, trigger="user")
