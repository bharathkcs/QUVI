"""Intake inbox (TRACK03 Step 2): every email the mailbox poller read for a project, and one-click Assign / Ignore."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.api.email_intake import file_email_as_bid, releve_later
from app.db import get_session
from app.deps import current_user
from app.models import Bid, Decision, EmailMessage, Package, User, now

router = APIRouter(prefix="/api/v1")
INBOX_LIMIT = 500
# stored status -> what the inbox shows
SHOWN = {"matched": "filed", "needs_user": "needs_answer", "correspondence": "not_a_bid", "ignored": "ignored",
         "unreadable": "unreadable", "reply": "reply", "shipping": "shipping"}    # shipping: TRACK03 Step 10


def email_out(e: EmailMessage, bid: Bid | None) -> dict[str, Any]:
    return {"id": e.id, "sender": e.sender, "subject": e.subject, "received_at": e.received_at,
            "status": SHOWN.get(e.status, e.status), "package_code": e.package_code, "match_method": e.match_method,
            "confidence": e.confidence, "note": e.note, "excerpt": (e.body_excerpt or "")[:280],
            "attachments": [{k: a.get(k) for k in ("name", "kind", "size", "read")} for a in (e.attachments or [])],
            "bid": {"id": bid.id, "vendor": bid.vendor_name, "version": bid.version} if bid else None}


@router.get("/projects/{project_id}/emails", response_model=None)
def list_emails(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """Every email read for this project, newest first."""
    own_project(db, user, project_id)
    rows = list(db.scalars(select(EmailMessage).where(EmailMessage.project_id == project_id)
                           .order_by(EmailMessage.received_at.desc()).limit(INBOX_LIMIT)))
    bids = {b.id: b for b in db.scalars(select(Bid).where(Bid.id.in_([e.bid_id for e in rows if e.bid_id])))}
    return [email_out(e, bids.get(e.bid_id or "")) for e in rows]


def _own_email(db: Session, user: User, email_id: str) -> EmailMessage:
    em = db.get(EmailMessage, email_id)
    if em is None:
        raise HTTPException(404, "Email not found.")
    try:
        own_project(db, user, em.project_id)
    except HTTPException as e:
        raise HTTPException(404, "Email not found.") from e
    return em


class AssignIn(BaseModel):
    package_id: str
    vendor_name: str = Field(min_length=1, max_length=120)


@router.post("/emails/{email_id}/assign", response_model=None)
def assign_email(email_id: str, body: AssignIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    """File the email's attachments as the named supplier's next bid version for the chosen package."""
    em = _own_email(db, user, email_id)
    p = own_project(db, user, em.project_id)
    pkg = db.get(Package, body.package_id)
    if pkg is None or pkg.project_id != p.id:
        raise HTTPException(404, "Package not found.")
    if not any(a.get("read") for a in (em.attachments or [])) and not em.body_excerpt:
        raise HTTPException(422, "This email has no file QUVI can read. Download it and add the bid by hand.")
    bid = file_email_as_bid(db, p, em, pkg, body.vendor_name.strip())
    db.commit()
    releve_later(db, p, pkg)
    return email_out(em, bid)


@router.post("/emails/{email_id}/ignore", response_model=None)
def ignore_email(email_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    em = _own_email(db, user, email_id)
    em.status = "ignored"
    for d in db.scalars(select(Decision).where(Decision.project_id == em.project_id, Decision.decision_type == "email_match",
                                               Decision.status == "pending")):
        if (d.subject or {}).get("email_message_id") == em.id:
            d.status, d.chosen, d.decided_at, d.decided_by = "done", "ignored", now(), user.email
    db.commit()
    return email_out(em, None)
