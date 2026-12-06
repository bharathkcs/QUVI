"""Decision helpers: the award / deviation / match / early-open handlers behind POST /decisions (split from routes_packages)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.conductor import workflow
from app.models import Decision, Package, Project, User, Vendor

if TYPE_CHECKING:
    from fastapi.responses import JSONResponse


class DecisionIn(BaseModel):
    decision_id: str
    chosen: str
    reason: str | None = None


def _stale_award_response(db: Session, user: User, d: Decision) -> JSONResponse | None:
    """X-03: the facts changed since the recommendation / approval, so the award must be re-approved."""
    from app.trust import decisions as decision_records

    if d.decision_type != "award" or d.status not in ("pending", decision_records.STALE):
        return None
    own_project(db, user, d.project_id)
    if not decision_records.check_stale(db, d):
        return None
    db.commit()
    from fastapi.responses import JSONResponse

    return JSONResponse(
        {
            "type": "about:blank",
            "title": "The facts changed since this was approved. Re-approve to award.",
            "status": 409,
            "detail": "inputs_changed",
            "reason": decision_records.STALE_REASON,
        },
        status_code=409,
        media_type="application/problem+json",
    )


def _has_reason(body: DecisionIn) -> bool:
    return bool(body.reason and body.reason.strip())


def _decide_award(db: Session, user: User, proj: Project, d: Decision, body: DecisionIn) -> None:
    from app.trust import decisions as decision_records

    pkg = db.scalar(select(Package).where(Package.project_id == proj.id, Package.code == d.subject["package_code"]))
    if pkg is None:
        raise HTTPException(404, "Package not found.")
    v = db.scalar(select(Vendor).where(Vendor.project_id == proj.id, Vendor.name == body.chosen))
    if v is not None and v.label == "HIGH_RISK" and not _has_reason(body):
        raise HTTPException(422, "This vendor is high risk. Type a reason to award anyway; it will be stored.")  # BR-11
    if body.chosen != d.subject.get("recommended") and not _has_reason(body):
        raise HTTPException(422, "Please give a reason for choosing another vendor.")
    from app.trust.audit_chain import MoneyGateError, write_money_event

    try:  # X-06: a money-moving action writes its event first
        write_money_event(
            db,
            proj.id,
            pkg.id if pkg else None,
            "award_requested",
            f"Award to {body.chosen} requested by {user.name}" + (f": {body.reason}" if body.reason else ""),
        )
    except MoneyGateError as e:
        raise HTTPException(503, str(e)) from e
    decision_records.record(db, d, "human:buyer")
    from app.conductor import graphs

    # the package graph is paused at await_award (interrupt); resuming it runs BR-12 fresh checks, the award
    # and the item flows. With no waiting thread (graphs off, or the comparison was re-run by hand) confirm directly.
    if not graphs.resume_award(db, proj, pkg, body.chosen, body.reason, user):
        workflow.ensure_fresh_vendor_checks(db, proj, pkg, body.chosen)  # BR-12
        workflow.on_award_confirmed(db, proj, pkg, body.chosen, body.reason, user)  # AWARD_CONFIRMED


def _decide_deviation(db: Session, user: User, proj: Project, d: Decision, body: DecisionIn) -> None:
    from app.models import Item, PassportEvent

    it = db.get(Item, (d.subject or {}).get("item_id"))
    accept = body.chosen in ("accept", "yes")
    if accept and not _has_reason(body):
        raise HTTPException(422, "Please give a reason for accepting this deviation.")
    if it is None or it.project_id != proj.id:
        return
    db.add(
        PassportEvent(
            project_id=proj.id,
            item_id=it.id,
            agent="US",
            confidence=1.0,
            status="ok",
            event_type="deviation_accepted" if accept else "deviation_rejected",
            run_id=(d.subject or {}).get("run_id"),
            summary=f"{(d.subject or {}).get('req_code') or 'Deviation'} "
            f"{'accepted' if accept else 'rejected'} by {user.name}" + (f": {body.reason}" if body.reason else ""),
        )
    )


def _decide_confirm_match(db: Session, proj: Project, d: Decision, body: DecisionIn) -> None:
    from app.models import Item
    from app.persist import record_alias

    it = db.get(Item, (d.subject or {}).get("item_id"))
    if it is not None and it.project_id == proj.id and body.chosen in ("yes", "confirm") and (d.subject or {}).get("alias"):
        record_alias(
            db, it, d.subject["alias"], d.subject.get("source") or "bid", d.subject.get("source_ref"), d.subject.get("confidence"), confirmed=True
        )


def _decide_open_bids_early(db: Session, user: User, proj: Project, d: Decision, body: DecisionIn) -> None:
    pkg = db.scalar(select(Package).where(Package.project_id == proj.id, Package.code == (d.subject or {}).get("package_code")))
    if pkg is not None and body.chosen in ("yes", "open") and pkg.status in ("open", "closed"):
        d.status = "done"  # the comparison creates the award card in the same request
        workflow.on_bid_deadline_passed(db, proj, pkg, actor=user.email)


def _decide_email_match(db: Session, d: Decision, body: DecisionIn) -> None:
    from app.models import EmailMessage

    em = db.get(EmailMessage, d.subject["email_message_id"])
    if em:
        em.status, em.package_code = ("matched", body.chosen) if body.chosen not in ("not_a_bid",) else ("correspondence", None)


def _apply_decision(db: Session, user: User, proj: Project, d: Decision, body: DecisionIn) -> None:
    if d.decision_type == "award":
        _decide_award(db, user, proj, d, body)
    elif d.decision_type == "accept_deviation":
        _decide_deviation(db, user, proj, d, body)
    elif d.decision_type == "confirm_match":
        _decide_confirm_match(db, proj, d, body)
    elif d.decision_type == "open_bids_early":
        _decide_open_bids_early(db, user, proj, d, body)
    elif d.decision_type == "email_match":
        _decide_email_match(db, d, body)
