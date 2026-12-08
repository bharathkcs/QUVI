"""Update ETA on an item (TRACK03 Step 10): the buyer records when the equipment will arrive (a supplier call, a carrier
page). Logged on the passport and the audit log; Delivery risk re-runs. The date must be a real date (422 otherwise)."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.common import own_item
from app.conductor import workflow
from app.conductor.tracking import apply_eta
from app.db import get_session
from app.deps import current_user
from app.models import User

router = APIRouter(prefix="/api/v1")


class EtaIn(BaseModel):
    eta: date
    note: str | None = Field(None, max_length=200)
    carrier: str | None = Field(None, max_length=60)
    tracking_number: str | None = Field(None, max_length=40)


@router.post("/items/{item_id}/eta")
def update_eta(item_id: str, body: EtaIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p, it = own_item(db, user, item_id)
    source = f"set by {user.name or user.email}" + (f": {body.note}" if body.note else "")
    apply_eta(db, p, it, body.eta, source, event="eta_updated", agent="US", actor=user.email,
              tracking={"carrier": body.carrier, "number": body.tracking_number})
    db.commit()
    r = workflow.latest_run(db, p.id, "A7", f"item:{it.code}")
    return {"item_code": it.code, "shipped_eta": body.eta.isoformat(), "risk": r.envelope if r else None}
