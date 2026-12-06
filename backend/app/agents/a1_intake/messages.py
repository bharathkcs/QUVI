"""A1-06: order confirmation and follow-ups in the vendor's preferred language (en / hi / ta), queued once through the
idempotent outbox (X-05, `app.conductor.outbox.enqueue`). The language is the one the vendor chose on the bid form
(`Bid.form["preferred_language"]`); anything else falls back to English."""
from __future__ import annotations
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.conductor import outbox
from app.models import Bid, Invite, OutboxMessage, Package, Vendor

LANGUAGES = ("en", "hi", "ta")

TEMPLATES: dict[str, dict[str, tuple[str, str]]] = {
    "order_confirmation": {
        "en": ("Order confirmation: {rfq_ref}",
               "Dear {vendor},\n\nYour order for {title} ({rfq_ref}) is confirmed. Please acknowledge receipt of this order "
               "and share your delivery schedule.\n\nThank you."),
        "hi": ("आदेश पुष्टि: {rfq_ref}",
               "प्रिय {vendor},\n\n{title} ({rfq_ref}) के लिए आपका आदेश पुष्टि हो गया है। कृपया आदेश की प्राप्ति की पुष्टि करें "
               "और डिलीवरी कार्यक्रम साझा करें।\n\nधन्यवाद।"),
        "ta": ("ஆணை உறுதிப்படுத்தல்: {rfq_ref}",
               "அன்புள்ள {vendor},\n\n{title} ({rfq_ref}) க்கான உங்கள் ஆணை உறுதிப்படுத்தப்பட்டது. ஆணையைப் பெற்றதை "
               "உறுதிசெய்து, விநியோக அட்டவணையைப் பகிரவும்.\n\nநன்றி."),
    },
    "follow_up": {
        "en": ("Follow-up {n}: {rfq_ref}",
               "Dear {vendor},\n\nWe have not yet received your acknowledgement of the order for {title} ({rfq_ref}). "
               "Please reply at your earliest convenience.\n\nThank you."),
        "hi": ("अनुस्मारक {n}: {rfq_ref}",
               "प्रिय {vendor},\n\n{title} ({rfq_ref}) के आदेश पर हमें अभी तक आपकी पुष्टि नहीं मिली है। कृपया जल्द से जल्द "
               "उत्तर दें।\n\nधन्यवाद।"),
        "ta": ("நினைவூட்டல் {n}: {rfq_ref}",
               "அன்புள்ள {vendor},\n\n{title} ({rfq_ref}) ஆணைக்கு உங்கள் உறுதிப்படுத்தல் இன்னும் கிடைக்கவில்லை. "
               "விரைவில் பதில் அளிக்கவும்.\n\nநன்றி."),
    },
}


def vendor_language(db: Session, pkg: Package, vendor: str) -> str:
    bid = db.scalar(select(Bid).where(Bid.package_id == pkg.id, Bid.vendor_name == vendor).order_by(Bid.version.desc()).limit(1))
    lang = str(((bid.form or {}) if bid else {}).get("preferred_language") or "en").lower()
    return lang if lang in LANGUAGES else "en"


def vendor_email(db: Session, pkg: Package, vendor: str) -> str | None:
    inv = db.scalar(select(Invite).where(Invite.package_id == pkg.id, Invite.vendor_name == vendor).limit(1))
    if inv is not None and inv.email:
        return inv.email
    v = db.scalar(select(Vendor).where(Vendor.project_id == pkg.project_id, Vendor.name == vendor))
    return v.email if v is not None and v.email else None


def _queue(db: Session, pkg: Package, vendor: str, purpose: str, version: int, extra: dict[str, Any] | None = None) -> OutboxMessage | None:
    to = vendor_email(db, pkg, vendor)
    if to is None:                                   # nobody to write to: the caller shows that, nothing is queued
        return None
    lang = vendor_language(db, pkg, vendor)
    subj, body = TEMPLATES[purpose][lang]
    vals = {"rfq_ref": pkg.rfq_ref, "title": pkg.title, "vendor": vendor, **(extra or {})}
    return outbox.enqueue(db, "email", f"package:{pkg.id}:vendor:{vendor}", str(version), purpose,
                          {"to": to, "subject": subj.format(**vals), "body": body.format(**vals), "language": lang})


def queue_order_confirmation(db: Session, pkg: Package, vendor: str) -> OutboxMessage | None:
    """Queued once per package award (same award = same idempotency key, never sent twice)."""
    return _queue(db, pkg, vendor, "order_confirmation", 1)


def queue_follow_up(db: Session, pkg: Package, vendor: str, n: int = 1) -> OutboxMessage | None:
    """Follow-up number n (each number is its own message)."""
    return _queue(db, pkg, vendor, "follow_up", int(n), {"n": int(n)})
