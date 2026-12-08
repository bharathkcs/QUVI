"""Intake inbox (TRACK03 gap plan, Step 2): one pass over the connected mailboxes and the pieces it needs.

- Each email goes to ONE project: the one whose package reference or invited supplier it matches, else the project with
  the closest reference, else the most recent active project (one triage question, never one per project).
- A mailbox serves every project its owner is a member of (`ProjectMember`), not only projects they created.
- Idempotent: the RFC Message-ID (when present) is the message key, so a lost cursor or a re-poll adds nothing; an
  identical attachment set from the same supplier links to the existing bid version (content hash).
- Attachments: PDF/XLSX are read, ZIPs are unpacked under the size/zip-bomb limits, a forwarded `.eml` is opened and its
  attachments taken; anything else is kept and listed as "not read". Every file is stored so the user can file it later.
- A supplier's "Re:" with the package reference answers the package's open clarification questions.
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.agents.a1_intake.email_match import BID_REFERENCE_PATTERN
from app.agents.a1_intake.files import ALLOWED, PARSED_KINDS, sniff
from app.models import Clarification, Invite, Package, Project, ProjectMember

log = logging.getLogger("pdesk.intake")
REPLY = re.compile(r"^\s*(?:re|aw|sv|antw)\s*:", re.I)
EML_DEPTH = 2
EXCERPT_CHARS = 2000
ANSWER_CHARS = 4000
AUTH_HINTS = ("authenticationfailed", "invalid credentials", "login failed", "reconnect", "authentication failed", "401 unauthorized")
RECONNECT = "The mailbox refused the saved password. Reconnect it in Settings → Connections."
RECONNECT_GMAIL = ("Google asked you to sign in again (it does this every 7 days while the app is in test mode). "
                   "Click Reconnect Gmail in Settings → Connections.")


def message_key(m: dict[str, Any], project_id: str) -> str:
    """The id used to recognise the same email again: its Message-ID header (else the provider's own id), per project,
    so one email CC'd to two buyers of the same project is filed once, while two different projects each get it."""
    mid = (m.get("message_id") or "").strip()
    return f"{project_id[:12]}:" + (f"mid:{mid}" if mid else str(m["provider_message_id"]))[:186]


def _open_eml(name: str, data: bytes, depth: int) -> list[tuple[str, bytes]]:
    if depth >= EML_DEPTH:
        return []
    inner = email.message_from_bytes(data)
    out: list[tuple[str, bytes]] = []
    for part in inner.walk():
        fn = part.get_filename()
        payload = part.get_payload(decode=True) if fn else None
        if fn and isinstance(payload, bytes):
            out += expand_eml(fn, payload, depth + 1)
    return out


def expand_eml(name: str, data: bytes, depth: int = 0) -> list[tuple[str, bytes]]:
    """A forwarded email attached as `.eml` is opened and its own attachments returned; any other file is returned as is."""
    if name.lower().endswith(".eml"):
        return [(name, data)] + _open_eml(name, data, depth)       # the .eml itself is kept and listed (not read)
    return [(name, data)]


def split_attachments(atts: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], list[tuple[str, bytes]]]:
    """(files the safety check and the agents can take, files kept but not read)."""
    readable: list[tuple[str, bytes]] = []
    other: list[tuple[str, bytes]] = []
    for name, data in atts:
        for n, d in expand_eml(name, data):
            (readable if sniff(d, n) in ALLOWED else other).append((n, d))
    return readable, other


def attachment_rows(email_id: str, files: list[Any], other: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    """Store every file under `email/<id>/` and describe it for the inbox. `files` are screened SafeFile objects."""
    from app.storage import storage
    rows = []
    entries = [(f.name, f.data, f.kind, f.kind in PARSED_KINDS) for f in files] + [(n, d, "other", False) for n, d in other]
    for i, (name, data, kind, read) in enumerate(entries):
        key = f"email/{email_id}/{i:03d}_{re.sub(r'[^A-Za-z0-9._-]+', '_', name)[-80:]}"
        storage().put(key, data)
        rows.append({"name": name, "kind": kind, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "key": key, "read": read})
    return rows


def body_answer(body: str) -> str:
    """The supplier's own words: quoted lines ('> …') and everything after 'On … wrote:' are dropped."""
    keep = []
    for line in body.splitlines():
        if re.match(r"^\s*On .+wrote:\s*$", line) or line.strip().startswith("-----Original Message"):
            break
        if not line.lstrip().startswith(">"):
            keep.append(line)
    return "\n".join(keep).strip()[:ANSWER_CHARS]


def answer_clarifications(db: Session, p: Project, m: dict[str, Any]) -> tuple[Package, list[Clarification]] | None:
    """A "Re:" from an invited supplier carrying a package reference answers that package's open questions."""
    if not REPLY.match(m.get("subject", "")):
        return None
    text = f"{m.get('subject', '')}\n{m.get('body', '')}"
    codes = [g.group(1).upper() for g in BID_REFERENCE_PATTERN.finditer(text)]
    pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code.in_(codes))) if codes else None
    if pkg is None:
        return None
    sender = (m.get("sender") or "").lower()
    inv = db.scalar(select(Invite).where(Invite.package_id == pkg.id, Invite.email == sender))
    if inv is None:
        return None
    open_q = list(db.scalars(select(Clarification).where(
        Clarification.package_id == pkg.id, Clarification.answer.is_(None),
        or_(Clarification.invite_id.is_(None), Clarification.invite_id == inv.id))))
    answer = body_answer(m.get("body", ""))
    if not open_q or not answer:
        return None
    for q in open_q:
        q.answer = f"{inv.vendor_name} (email {datetime.now(timezone.utc):%Y-%m-%d}): {answer}"
    return pkg, open_q


def _projects_for(db: Session, user_id: str) -> list[Project]:
    member_of = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
    q = select(Project).where(Project.archived.is_(False), or_(Project.created_by == user_id, Project.id.in_(member_of)))
    return list(db.scalars(q.order_by(Project.created_at.desc())))


def _score(db: Session, p: Project, m: dict[str, Any]) -> int:
    text = f"{m.get('subject', '')}\n{m.get('body', '')}".upper()
    codes = list(db.scalars(select(Package.code).where(Package.project_id == p.id)))
    if any(f"RFQ-{c.upper()}" in text for c in codes):
        return 3
    sender = (m.get("sender") or "").lower()
    invited = db.scalars(select(Invite.email).join(Package, Invite.package_id == Package.id).where(Package.project_id == p.id))
    if sender and any(e.lower() == sender for e in invited):
        return 2
    return 1 if any(c.upper().split("-")[0] in text for c in codes) else 0


def choose_project(db: Session, projects: list[Project], m: dict[str, Any]) -> Project | None:
    """Best match; ties (including "no match anywhere") go to the most recent active project (list is newest first)."""
    if not projects:
        return None
    scored = [(_score(db, p, m), -i, p) for i, p in enumerate(projects)]
    return max(scored, key=lambda t: (t[0], t[1]))[2]


def _note_check(integ: Any, read: int, error: str | None) -> None:
    integ.config = {**(integ.config or {}), "last_checked_at": datetime.now(timezone.utc).isoformat(), "last_read": read,
                    "last_error": error}


def _fetch(db: Session, integ: Any) -> tuple[list[dict[str, Any]], Any]:
    from app.agents.a1_intake import oauth
    from app.agents.a1_intake.mail_providers import GraphProvider, IMAPProvider
    from app.api.routes_items import imap_password
    if integ.provider == "imap":
        pw = imap_password(integ.user_id, integ.config)
        if not pw:
            raise imaplib.IMAP4.error("reconnect: no stored password")
        prov = IMAPProvider(integ.config["host"], integ.config["user"], pw, integ.config.get("folder", "INBOX"))
        return prov.fetch_since(int(integ.cursor or 0))
    tok, cfg = oauth.access_token(integ.provider, integ.config)
    if cfg is not integ.config:
        integ.config = {**integ.config, **cfg}  # refreshed token, stored encrypted; keeps the backfill progress
    if integ.provider == "gmail":
        from app.agents.a1_intake import gmail_sync
        return gmail_sync.fetch(db, integ, tok)
    return GraphProvider(tok).fetch_since(integ.cursor)


def _poll_one(db: Session, integ: Any) -> int:
    from app.api.email_intake import process_email
    try:
        msgs, cursor = _fetch(db, integ)
    except (OSError, httpx.HTTPError, imaplib.IMAP4.error, ValueError, KeyError, RuntimeError) as e:   # network, sign-in, provider answers
        auth = any(h in str(e).lower() for h in AUTH_HINTS)
        log.warning("mail poll failed for %s: %s", integ.provider, type(e).__name__)
        integ.status = "error" if auth else integ.status
        again = RECONNECT_GMAIL if integ.provider == "gmail" else RECONNECT
        _note_check(integ, 0, again if auth else "Could not reach the mailbox; QUVI will try again at the next check.")
        db.commit()
        return 0
    projects = _projects_for(db, integ.user_id)
    for m in msgs:
        p = choose_project(db, projects, m)
        if p is not None:
            process_email(db, p, {**m, "provider": integ.provider, "provider_message_id": message_key(m, p.id)}, m["attachments"])
    integ.cursor = str(cursor) if cursor is not None else integ.cursor
    _note_check(integ, len(msgs), None)
    db.commit()
    return len(msgs)


def poll_mailboxes(db: Session) -> int:
    """One pass over every connected mailbox (IMAP, Gmail, Outlook). Returns messages read."""
    from app.models import Integration
    from app import runtime_config
    gmail_on = bool(runtime_config.get(db, "features.gmail_connect"))
    total = 0
    for integ in db.query(Integration).filter(Integration.status == "connected").all():
        if integ.provider == "gmail" and not gmail_on:
            continue                                  # admin console switched "Connect your Gmail" off
        total += _poll_one(db, integ)
    return total
