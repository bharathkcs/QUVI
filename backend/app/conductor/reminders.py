"""A2-01: vendor certificate expiry reminders, queued once per certificate and expiry date through the outbox."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conductor import outbox
from app.models import Certificate, OutboxMessage, User, Vendor

REMINDER_DAYS = 30
LOOKBACK_DAYS = 90            # certificates expired longer ago than this are not chased
MAX_TEXT = 80


def _clean(value: object) -> str:
    """Single line, no control characters, capped: safe for an email subject."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(value or "")).split())[:MAX_TEXT]


def _subject(cert: Certificate, vendor: Vendor, days: int) -> tuple[str, str]:
    name, kind, number = _clean(vendor.name), _clean(cert.kind), _clean(cert.number)
    when = f"expires in {days} day(s)" if days >= 0 else f"expired {-days} day(s) ago"
    subject = f"Certificate {when}: {name} ({kind})"
    body = (f"{name}'s {kind.upper()} certificate{f' {number}' if number else ''} {when} "
            f"(valid to {cert.valid_to}). Ask the vendor for a renewed certificate before any award or PO.")
    return subject, body


def queue_certificate_reminders(db: Session, today: date | None = None, horizon_days: int = REMINDER_DAYS) -> int:
    """Queue one email per (certificate, valid_to) that expires within the horizon or has expired, to the project
    owner. Idempotent: a repeat run queues nothing. Returns the number of newly queued messages."""
    from app.models import Project
    today = today or date.today()
    q = (select(Certificate, Vendor, User).join(Vendor, Certificate.vendor_id == Vendor.id)
         .join(Project, Vendor.project_id == Project.id).join(User, Project.created_by == User.id)
         .where(Certificate.valid_to.is_not(None), Certificate.valid_to <= today + timedelta(days=horizon_days),
                Certificate.valid_to >= today - timedelta(days=LOOKBACK_DAYS)))
    queued = 0
    for cert, vendor, owner in db.execute(q).all():
        if not owner.email:
            continue
        valid_to = cert.valid_to
        if valid_to is None:                          # excluded by the query; keeps the type narrow
            continue
        subject, body = _subject(cert, vendor, (valid_to - today).days)
        key = outbox.message_key("email", f"certificate:{cert.id}", valid_to.isoformat(), "certificate_expiry")
        fresh = db.scalar(select(OutboxMessage.id).where(OutboxMessage.idempotency_key == key)) is None
        outbox.enqueue(db, "email", f"certificate:{cert.id}", valid_to.isoformat(), "certificate_expiry",
                       {"to": owner.email, "subject": subject, "body": body})
        queued += int(fresh)
    db.flush()
    return queued
