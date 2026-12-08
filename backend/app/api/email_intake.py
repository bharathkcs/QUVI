"""Inbound email intake (A1): match a message to a package, screen its body and attachments, and record a bid version.

TRACK03 Step 2: every attachment is stored and listed on the email (read / not read), so an email that needs an answer
can be filed by hand later (`file_email_as_bid`); a supplier's reply to a clarification answers it and re-runs Bid
leveling; an attachment set that fails the safety checks marks the email "unreadable" with the reason."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services
from app.agents.a1_intake.dedupe import content_hash
from app.agents.a1_intake.email_match import Match, match_email
from app.agents.a1_intake.files import SafeFile, UploadRejected, bid_kind, check_files, check_xlsx, unparsed_warnings
from app.agents.a1_intake.inbox import EXCERPT_CHARS, answer_clarifications, attachment_rows, split_attachments
from app.agents.a1_intake.tokens import receipt_number
from app.models import (
    Bid,
    Decision,
    EmailMessage,
    Invite,
    Item,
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


def _screen(atts: list[tuple[str, bytes]]) -> tuple[list[SafeFile], list[tuple[str, bytes]]]:
    """Unpack (.eml, ZIP) and run the safety checks. Raises UploadRejected for a zip bomb, unsafe path, virus or size."""
    readable, other = split_attachments(atts)
    safe = check_files(readable)
    check_xlsx(safe)  # A1-03: XLSX safety limits before storing
    return safe, other


def _file_matched_bid(db: Session, p: Project, m: dict[str, Any], safe: list[SafeFile], mt: Match, em: EmailMessage,
                      out: dict[str, Any]) -> None:
    """Link an identical re-send, else store a new bid version."""
    pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == mt.package_code))
    if pkg is None:
        raise LookupError(f"matched package {mt.package_code!r} is not in project {p.id}")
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
        em.bid_id, em.note = same.id, f"Same files as version {same.version}; linked, no new version."
        return
    bid = _store_bid_version(db, p, m, pkg, mt, em, safe, vendor, h, out)
    em.bid_id = bid.id


def _store_bid_version(db: Session, p: Project, m: dict[str, Any], pkg: Package, mt: Match, em: EmailMessage, safe: list[Any],
                       vendor: str, h: str, out: dict[str, Any]) -> Bid:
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
    bid = Bid(
        package_id=pkg.id,
        vendor_name=vendor,
        source="email",
        version=v,
        receipt_no=receipt_number(pkg.code, 0, v),
        document_ids=ids + [body_doc.id],
        status="open" if pkg.unsealed_at else "sealed",
        content_hash=h,
    )
    db.add(bid)
    db.flush()
    return bid


def _new_message(db: Session, p: Project, m: dict[str, Any], mt: Match) -> EmailMessage:
    em = EmailMessage(project_id=p.id, provider=m["provider"], provider_message_id=m["provider_message_id"], sender=m["sender"],
                      subject=m["subject"][:500], status=mt.status, package_code=mt.package_code, match_method=mt.method,
                      confidence=mt.confidence, evidence=mt.evidence, body_excerpt=(m.get("body") or "")[:EXCERPT_CHARS])
    db.add(em)
    db.flush()
    return em


def releve_later(db: Session, p: Project, pkg: Package) -> None:
    """New input for an opened package: Bid leveling runs again as a background job (Step 1)."""
    if pkg.unsealed_at is None:
        return
    from app import jobs
    from app.api import job_handlers  # noqa: F401  # registers the job kinds
    jobs.submit(db, kind="leveling_run", project_id=p.id, target=f"package:{pkg.id}", user_id=None, params={"package_id": pkg.id})


def _handle_reply(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]]) -> dict[str, Any] | None:
    found = answer_clarifications(db, p, m)
    if found is None:
        return None
    pkg, answered = found
    em = _new_message(db, p, m, Match("reply", pkg.code, None, "clarification_reply", 1.0))
    em.note = f"Answered {len(answered)} open question(s)."
    out: dict[str, Any] = {"status": "reply", "package_code": pkg.code, "answered": [q.id for q in answered]}
    if atts:                                   # a reply with a revised quote is also a new bid version
        mt, _ = _match(db, p, m, atts)
        _file_or_flag(db, p, m, atts, mt, em, out)
        em.status = "reply"
    db.commit()
    releve_later(db, p, pkg)
    return out


def _file_or_flag(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]], mt: Match, em: EmailMessage,
                  out: dict[str, Any]) -> None:
    """Screen and store the attachments; file the bid when matched. A failed safety check marks the email unreadable."""
    try:
        safe, other = _screen(atts)
    except UploadRejected as e:
        em.status, em.note = "unreadable", str(e)
        out["rejected"] = str(e)
        return
    em.attachments = attachment_rows(em.id, safe, other)
    if mt.status == "matched" and mt.package_code:
        _file_matched_bid(db, p, m, safe, mt, em, out)


def _handle_shipping(db: Session, p: Project, m: dict[str, Any]) -> dict[str, Any] | None:
    """TRACK03 Step 10: a shipping notice naming one of the project's items moves that item's ETA (Delivery risk re-runs)."""
    from app.agents.a1_intake.shipping import parse_shipping
    from app.conductor.tracking import apply_eta
    items = {it.code: it for it in db.scalars(select(Item).where(Item.project_id == p.id))}
    n = parse_shipping(m.get("subject") or "", m.get("body") or "", list(items))
    if n is None or len(n.item_codes) != 1:
        return None                                       # not a notice, or no single item named: normal intake decides
    it = items[n.item_codes[0]]
    em = _new_message(db, p, m, Match("shipping", None, None, "shipping_notice", 1.0))
    em.note = f"Shipping notice for {it.code}: " + "; ".join(f"{k}: {v}" for k, v in n.evidence.items())
    tracking = {"carrier": n.carrier, "number": n.tracking_number, "ship_date": n.ship_date.isoformat() if n.ship_date else None,
                "po_refs": n.po_refs or None}
    if n.eta is not None:
        apply_eta(db, p, it, n.eta, f"shipping notice from {m.get('sender', 'email')}", event="shipped", agent="A1", tracking=tracking)
    else:
        it.tracking = {**(it.tracking or {}), **{k: v for k, v in tracking.items() if v}}
        em.note += " (no ETA printed: expected arrival unchanged)"
    db.commit()
    return {"status": "shipping", "item_code": it.code, "eta": n.eta.isoformat() if n.eta else None, "tracking": n.tracking_number}


def process_email(db: Session, p: Project, m: dict[str, Any], atts: list[tuple[str, bytes]]) -> dict[str, Any]:
    if db.scalar(select(EmailMessage).where(EmailMessage.provider == m["provider"], EmailMessage.provider_message_id == m["provider_message_id"])):
        return {"status": "duplicate"}
    shipped = _handle_shipping(db, p, m)
    if shipped is not None:
        return shipped
    reply = _handle_reply(db, p, m, atts)
    if reply is not None:
        return reply
    mt, pkgs = _match(db, p, m, atts)
    em = _new_message(db, p, m, mt)
    out: dict[str, Any] = {"status": mt.status, "package_code": mt.package_code, "method": mt.method,
                           "confidence": mt.confidence, "vendor": mt.vendor}
    if atts:
        _file_or_flag(db, p, m, atts, mt, em, out)
    elif mt.status == "matched" and mt.package_code:   # a price in the body only: the body is the bid
        _file_matched_bid(db, p, m, [], mt, em, out)
    if mt.status == "needs_user" and em.status != "unreadable":
        db.add(Decision(project_id=p.id, decision_type="email_match", subject={
            "email_message_id": em.id, "summary": f"Is this email from {m['sender']} a bid for one of your packages?", "options": list(pkgs)}))
    db.commit()
    if mt.status == "matched" and em.bid_id and mt.package_code:
        pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == mt.package_code))
        if pkg is not None:
            releve_later(db, p, pkg)
    return out


def file_email_as_bid(db: Session, p: Project, em: EmailMessage, pkg: Package, vendor: str) -> Bid | None:
    """Intake inbox "Assign to package": the stored attachments become the supplier's next bid version."""
    from app.storage import storage
    rows = [a for a in (em.attachments or []) if a.get("read")]
    safe = [SafeFile(a["name"], storage().get(a["key"]), a["kind"]) for a in rows]
    m = {"sender": em.sender, "subject": em.subject, "body": em.body_excerpt or ""}
    mt = Match("matched", pkg.code, vendor, "user_assigned", 1.0)
    out: dict[str, Any] = {}
    _file_matched_bid(db, p, m, safe, mt, em, out)
    em.status, em.package_code, em.match_method = "matched", pkg.code, "user_assigned"
    bid = db.get(Bid, em.bid_id) if em.bid_id else None
    for d in db.scalars(select(Decision).where(Decision.project_id == p.id, Decision.decision_type == "email_match",
                                               Decision.status == "pending")):
        if (d.subject or {}).get("email_message_id") == em.id:
            d.status, d.chosen, d.decided_at = "done", pkg.code, now()
    return bid
