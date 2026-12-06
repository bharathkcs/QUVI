"""Inbound email intake (A1): match a message to a package, screen its body and attachments, and record a bid version."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services
from app.agents.a1_intake.dedupe import content_hash
from app.agents.a1_intake.email_match import Match, match_email
from app.agents.a1_intake.files import UploadRejected, bid_kind, check_files, check_xlsx, unparsed_warnings
from app.agents.a1_intake.tokens import receipt_number
from app.models import (
    Bid,
    Decision,
    EmailMessage,
    Invite,
    Package,
    Project,
    now,
)


def _match(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]]) -> tuple[Match, dict[str, dict[str, Any]]]:
    """Match the message against the project's open packages and invited vendors (A1 email match)."""
    pkgs: dict[str, dict[str, Any]] = {
        k.code: {} for k in db.scalars(select(Package).where(Package.project_id == p.id, Package.status.in_(["open", "draft"])))
    }
    invites = [
        {"vendor": i.vendor_name, "email": i.email, "package_code": code}
        for i, code in db.execute(select(Invite, Package.code).join(Package, Invite.package_id == Package.id).where(Package.project_id == p.id))
    ]
    mt = match_email(m["sender"], m["subject"], m.get("body", ""), bool(atts), pkgs, invites)
    return mt, pkgs


def _file_matched_bid(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]], mt: Match, em: EmailMessage,
                      out: dict[str, Any]) -> dict[str, Any] | None:
    """Screen the attachments, link an identical re-send, else store a new bid version. A returned dict ends the request."""
    pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == mt.package_code))
    if pkg is None:
        raise LookupError(f"matched package {mt.package_code!r} is not in project {p.id}")
    try:
        safe = check_files(atts)
        check_xlsx(safe)  # A1-03: XLSX safety limits before storing
    except UploadRejected as e:
        db.commit()
        return out | {"rejected": str(e)}
    out["warnings"] = unparsed_warnings(safe)  # A1-03: no silent ignore
    vendor = mt.vendor or m["sender"]
    h = content_hash([(s.name, s.data) for s in safe] or [("body.txt", m.get("body", "").encode())])
    out["content_hash"] = h
    same = db.scalar(
        select(Bid).where(Bid.package_id == pkg.id, Bid.vendor_name == vendor, Bid.content_hash == h).order_by(Bid.version.desc()).limit(1)
    )
    if same is not None:  # A1-02: identical re-send -> link, no new version
        same.resent_at = (list(same.resent_at or []) + [now().isoformat()])[-100:]  # bounded: a resend loop can't grow it
        out["resent_of"] = {"bid_id": same.id, "version": same.version, "note": f"re-sent on {now().date().isoformat()}"}
        db.commit()
        return out
    _store_bid_version(db, p, m, pkg, mt, em, safe, vendor, h, out)
    return None


def _store_bid_version(db: Session, p: Project, m: dict[str, Any], pkg: Package, mt: Match, em: EmailMessage, safe: list[Any],
                       vendor: str, h: str, out: dict[str, Any]) -> None:
    """Ingest the screened body and attachments and add the next sealed (or open) bid version."""
    body_doc = services.ingest_document(
        db, p, "email_body", f"email_{em.id[:8]}.txt", m.get("body", "").encode(), package=pkg, vendor_name=mt.vendor, trusted_text=True
    )
    from app.trust.injection import screen_text  # A1-01: the body is screened like any attachment

    flagged = screen_text(m.get("body", ""), document=body_doc.filename)
    if flagged:
        body_doc.suspicious_content = list(body_doc.suspicious_content or []) + flagged
    out["body_flagged"] = len(flagged)
    ids = [services.ingest_document(db, p, bid_kind(s), s.name, s.data, package=pkg, vendor_name=mt.vendor).id for s in safe]
    prev = db.scalar(select(Bid).where(Bid.package_id == pkg.id, Bid.vendor_name == vendor).order_by(Bid.version.desc()).limit(1))
    v = (prev.version + 1) if prev else 1
    db.add(
        Bid(
            package_id=pkg.id,
            vendor_name=vendor,
            source="email",
            version=v,
            receipt_no=receipt_number(pkg.code, 0, v),
            document_ids=ids + [body_doc.id],
            status="open" if pkg.unsealed_at else "sealed",
            content_hash=h,
        )
    )


def process_email(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]]) -> dict[str, Any]:
    if db.scalar(select(EmailMessage).where(EmailMessage.provider == m["provider"], EmailMessage.provider_message_id == m["provider_message_id"])):
        return {"status": "duplicate"}
    mt, pkgs = _match(db, p, m, atts)
    em = EmailMessage(
        project_id=p.id,
        provider=m["provider"],
        provider_message_id=m["provider_message_id"],
        sender=m["sender"],
        subject=m["subject"],
        status=mt.status,
        package_code=mt.package_code,
        match_method=mt.method,
        confidence=mt.confidence,
        evidence=mt.evidence,
    )
    db.add(em)
    db.flush()
    out: dict[str, Any] = {
        "status": mt.status,
        "package_code": mt.package_code,
        "method": mt.method,
        "confidence": mt.confidence,
        "vendor": mt.vendor,
    }
    if mt.status == "needs_user":
        db.add(
            Decision(
                project_id=p.id,
                decision_type="email_match",
                subject={
                    "email_message_id": em.id,
                    "summary": f"Is this email from {m['sender']} a bid for one of your packages?",
                    "options": list(pkgs),
                },
            )
        )
    elif mt.status == "matched":
        early = _file_matched_bid(db, p, m, atts, mt, em, out)
        if early is not None:
            return early
    db.commit()
    return out


