"""W5: vendor delivery history. CSV import (admin) and "mark this item delivered" (project owner/approver)."""
from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.a5_lead_time import delivery_history as dh
from app.api.common import own_item
from app.auth import roles
from app.db import get_session
from app.deps import current_user
from app.models import AuditLog, User

router = APIRouter(prefix="/api/v1")
log = logging.getLogger(__name__)


class DeliveredIn(BaseModel):
    delivered_on: date


@router.post("/vendors/delivery-history/import")
async def import_delivery_history(replace: bool = False, file: UploadFile = File(...), user: User = Depends(current_user),
                                  db: Session = Depends(get_session)) -> dict[str, object]:
    """Admin only (the history is shared by every project). Columns: vendor, quoted_weeks, actual_weeks; optional
    category, item_code, order_date (YYYY-MM-DD). `replace=true` swaps earlier imports; delivered-PO rows stay."""
    if not roles.is_admin(user.email):
        raise HTTPException(403, "Only an administrator can import delivery history.")
    data = await file.read(dh.MAX_IMPORT_BYTES + 1)
    try:
        n = dh.import_history(db, data, replace=replace)
    except dh.HistoryImportError as e:
        raise HTTPException(422, str(e)) from e
    db.add(AuditLog(actor=user.email, action="delivery_history.replace" if replace else "delivery_history.import",
                    target="vendor_delivery_history", before=None, after={"imported": n, "replaced": replace}))
    db.commit()
    log.info("delivery history import by %s: %d rows, replace=%s", user.email, n, replace)
    return {"imported": n, "replaced": replace}


@router.post("/items/{item_id}/delivered")
def mark_delivered(item_id: str, body: DeliveredIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, object]:
    """Record the delivery of this item's PO: it joins the vendor's history for future lead-time estimates."""
    p, it = own_item(db, user, item_id)
    roles.require_role(db, user, p, roles.AWARD_ROLES, "Only the project owner or an approver can record a delivery.")
    try:
        row = dh.record_delivery(db, it, body.delivered_on)
    except dh.HistoryImportError as e:
        raise HTTPException(422, str(e)) from e
    db.commit()
    return {"vendor": row.vendor_name, "quoted_weeks": row.quoted_weeks, "actual_weeks": row.actual_weeks,
            "history_orders": len(dh.history_for(db, row.vendor_name, project_id=p.id))}
