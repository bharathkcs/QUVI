"""Connect your Gmail: read only supplier-related email, without anyone forwarding or filing it.

- Read-only (gmail.readonly). Nothing is sent, deleted or marked as read.
- On connect, the past N days (console: intake.gmail_backfill_days) are read in small batches, one batch per scheduler
  minute; after that every new email is checked as it arrives (Gmail history).
- Gmail's own search narrows the past mail to likely supplier mail (quotes, RFQs, orders, invoices, delivery, known
  suppliers); then `is_supplier_mail` decides with built-in rules (no AI cost). Anything else is skipped and NOT stored.
- The supplier emails go through the normal intake (inbox.process), so bids land in their package and the rest wait in
  the Intake inbox.
"""
from __future__ import annotations

import base64
import logging
import re
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.a1_intake.email_match import BID_REFERENCE_PATTERN
from app.agents.a1_intake.mail_providers import _parse_rfc822

log = logging.getLogger("pdesk.gmail")
API = "https://gmail.googleapis.com/gmail/v1/users/me"
BATCH = 20                       # past emails looked at per scheduler minute
TIMEOUT_S = 20
MAX_KNOWN_SENDERS = 30
BODY_CHARS = 4000
KEYWORDS = ("quotation", "quote", "rfq", "offer", "proposal", "bid", "tender", "purchase order", "price list", "invoice",
            "proforma", "datasheet", "data sheet", "submittal", "delivery", "dispatch", "lead time", "techno-commercial",
            "specification", "enquiry", "inquiry", "supplier", "vendor", "gst", "freight", "warranty")
_WORDS = re.compile(r"\b(" + "|".join(re.escape(k) for k in KEYWORDS) + r")\b", re.I)
SKIP_SENDER = re.compile(r"(no-?reply|newsletter|notification|mailer-daemon|marketing|promo|digest|alerts?@)", re.I)
DOC_TYPES = (".pdf", ".xlsx", ".xls", ".csv", ".zip", ".docx", ".doc", ".eml")


def known_senders(db: Session, user_id: str) -> set[str]:
    """Supplier addresses this person already invited, in any project they can see."""
    from app.agents.a1_intake.inbox import _projects_for
    from app.models import Invite, Package

    ids = [p.id for p in _projects_for(db, user_id)]
    if not ids:
        return set()
    rows = db.scalars(select(Invite.email).join(Package, Invite.package_id == Package.id).where(Package.project_id.in_(ids)))
    return {e.strip().lower() for e in rows if e}


def search_query(days: int, senders: set[str]) -> str:
    words = " OR ".join(f'"{k}"' if " " in k else k for k in KEYWORDS)
    who = " OR ".join(sorted(senders)[:MAX_KNOWN_SENDERS])
    pick = f"({words} OR from:({who}))" if who else f"({words})"
    return f"newer_than:{max(days, 1)}d -category:promotions -category:social {pick}"


def is_supplier_mail(m: dict[str, Any], known: set[str]) -> bool:
    """Built-in rules: a known supplier, a package reference, or supplier words backed by a document or a second word."""
    sender = (m.get("sender") or "").strip().lower()
    if sender in known:
        return True
    if SKIP_SENDER.search(sender):
        return False
    text = f"{m.get('subject', '')}\n{(m.get('body') or '')[:BODY_CHARS]}"
    if BID_REFERENCE_PATTERN.search(text):
        return True
    hits = {w.lower() for w in _WORDS.findall(text)}
    has_doc = any(str(name).lower().endswith(DOC_TYPES) for name, _ in m.get("attachments") or [])
    return bool(hits) and (has_doc or len(hits) >= 2)


def _get(token: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    r = httpx.get(f"{API}/{path}", headers={"Authorization": f"Bearer {token}"}, params=params or {}, timeout=TIMEOUT_S)
    r.raise_for_status()
    out: dict[str, Any] = r.json()
    return out


def account(token: str) -> str:
    return str(_get(token, "profile").get("emailAddress") or "")


def start_state(token: str, days: int) -> tuple[str | None, dict[str, Any]]:
    """Right after connecting: new mail is read from this moment (history id); past mail is queued as a backfill."""
    history = str(_get(token, "profile").get("historyId") or "") or None
    return history, {"days": days, "next": None, "done": days <= 0, "looked": 0, "kept": 0, "skipped": 0}


def _new_ids(token: str, cursor: str | None) -> tuple[list[str], str | None]:
    if not cursor:
        return [], str(_get(token, "profile").get("historyId") or "") or None
    try:
        j = _get(token, "history", {"startHistoryId": cursor, "historyTypes": "messageAdded"})
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:            # 404: the history id is too old; start again from now
            raise
        return [], str(_get(token, "profile").get("historyId") or "") or None
    ids = [m["message"]["id"] for h in j.get("history", []) for m in h.get("messagesAdded", [])]
    return ids, str(j.get("historyId") or cursor)


def _backfill_ids(token: str, state: dict[str, Any], senders: set[str]) -> tuple[list[str], dict[str, Any]]:
    if state.get("done"):
        return [], state
    params: dict[str, Any] = {"q": search_query(int(state.get("days") or 0), senders), "maxResults": BATCH}
    if state.get("next"):
        params["pageToken"] = state["next"]
    j = _get(token, "messages", params)
    nxt = j.get("nextPageToken")
    return [m["id"] for m in j.get("messages", [])], {**state, "next": nxt, "done": not nxt}


def _message(token: str, mid: str) -> dict[str, Any]:
    raw = _get(token, f"messages/{mid}", {"format": "raw"})
    return _parse_rfc822(base64.urlsafe_b64decode(raw["raw"]), f"gmail:{mid}")


def fetch(db: Session, integ: Any, token: str) -> tuple[list[dict[str, Any]], str | None]:
    """New mail plus the next backfill batch, filtered to supplier mail. Updates the backfill progress on `integ`."""
    known = known_senders(db, integ.user_id)
    state = dict((integ.config or {}).get("backfill") or {"done": True})
    new, cursor = _new_ids(token, integ.cursor)
    old, state = _backfill_ids(token, state, known)
    kept: list[dict[str, Any]] = []
    looked = 0
    for mid in dict.fromkeys(new + old):              # keep order, drop repeats
        m = _message(token, mid)
        looked += 1
        if is_supplier_mail(m, known):
            kept.append(m)
    state.update(looked=int(state.get("looked", 0)) + looked, kept=int(state.get("kept", 0)) + len(kept),
                 skipped=int(state.get("skipped", 0)) + looked - len(kept))
    integ.config = {**(integ.config or {}), "backfill": state}
    return kept, cursor


def status(integ: Any | None) -> dict[str, Any] | None:
    """What the Settings card shows: connected or needs a fresh sign-in, and how far the reading has got."""
    if integ is None:
        return None
    cfg = integ.config or {}
    b = cfg.get("backfill") or {}
    return {"status": integ.status, "account": cfg.get("account"), "connected_at": cfg.get("connected_at"),
            "last_checked_at": cfg.get("last_checked_at"), "error": cfg.get("last_error"),
            "past_days": b.get("days"), "past_done": bool(b.get("done", True)), "looked": b.get("looked", 0),
            "kept": b.get("kept", 0), "skipped": b.get("skipped", 0)}
