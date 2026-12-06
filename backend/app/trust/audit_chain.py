"""Hash-chained audit log (IMPROVEMENT_PLAN X-06).

Every new `passport_events` row gets `prev_hash` (the hash of the chain tail) and
`hash = sha256(prev_hash || canonical_json(event))`, computed in a `before_flush` hook at INSERT time.
Rows are never updated (the table stays append-only). `verify_chain` walks the chain from its first row
and returns the first row whose stored hash does not match its content, or a row the chain no longer reaches.
Rows written before the chain existed (hash NULL) are skipped and counted.

Money-moving actions call `write_money_event` first: if the event cannot be written, the action fails.
"""
from __future__ import annotations
from typing import Any

import hashlib
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PassportEvent, new_id, now

log = logging.getLogger("trust.audit_chain")
GENESIS = ""
_FIELDS = ("id", "project_id", "item_id", "package_id", "agent", "event_type", "summary", "confidence", "status", "run_id")


class MoneyGateError(RuntimeError):
    """The audit event for a money-moving action could not be written; the action must not proceed."""


def _ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="microseconds")


def canonical_event(ev: PassportEvent) -> str:
    d = {k: getattr(ev, k) for k in _FIELDS}
    d["created_at"] = _ts(ev.created_at)
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def event_hash(prev_hash: str | None, ev: PassportEvent) -> str:
    return hashlib.sha256(((prev_hash or GENESIS) + canonical_event(ev)).encode("utf-8")).hexdigest()


def _tail(session: Session) -> str | None:
    """Hash of the last chained row: a hash no other row points back to (latest first if several)."""
    pointed = select(PassportEvent.prev_hash).where(PassportEvent.prev_hash.is_not(None))
    q = (select(PassportEvent.hash).where(PassportEvent.hash.is_not(None), PassportEvent.hash.not_in(pointed))
         .order_by(PassportEvent.created_at.desc()).limit(1))
    return session.execute(q).scalar()


def _chain_new_events(session: Session) -> None:
    new = [o for o in session.new if isinstance(o, PassportEvent) and o.hash is None]
    if not new:
        return
    with session.no_autoflush:
        prev = _tail(session)
    for ev in new:
        if ev.id is None:
            ev.id = new_id()
        if ev.created_at is None:
            ev.created_at = now()
        ev.prev_hash = prev
        ev.hash = event_hash(prev, ev)
        prev = ev.hash


@sa_event.listens_for(Session, "before_flush")
def _before_flush(session: Session, flush_context: Any, instances: Any) -> None:
    _chain_new_events(session)


def write_money_event(db: Session, project_id: str, package_id: str | None, event_type: str, summary: str,
                      agent: str = "US") -> PassportEvent:
    """Write (and flush) the audit event for a money-moving action before the action runs."""
    try:
        ev = PassportEvent(project_id=project_id, package_id=package_id, agent=agent, event_type=event_type, summary=summary,
                           confidence=1.0, status="ok")
        db.add(ev)
        _chain_new_events(db)
        db.flush()
        return ev
    except Exception as e:
        log.error("money gate: could not write %s event: %s", event_type, e)
        raise MoneyGateError(f"The audit event for '{event_type}' could not be written, so the action was not taken.") from e


def verify_chain(db: Session) -> dict[str, Any]:
    rows = list(db.scalars(select(PassportEvent).order_by(PassportEvent.created_at, PassportEvent.id)))
    chained = [r for r in rows if r.hash is not None]
    legacy = len(rows) - len(chained)
    children: dict[str | None, list[PassportEvent]] = {}
    for r in chained:
        children.setdefault(r.prev_hash, []).append(r)
    seen: set[str] = set()
    frontier = list(children.get(None, []))
    checked = 0
    while frontier:
        r = frontier.pop(0)
        if r.id in seen:
            continue
        seen.add(r.id)
        checked += 1
        if event_hash(r.prev_hash, r) != r.hash:
            return {"ok": False, "broken_id": r.id, "reason": "hash_mismatch", "checked": checked, "legacy_unchained": legacy}
        frontier.extend(children.get(r.hash, []))
    orphan = next((r for r in chained if r.id not in seen), None)
    if orphan is not None:
        return {"ok": False, "broken_id": orphan.id, "reason": "not_reachable_from_chain", "checked": checked,
                "legacy_unchained": legacy}
    return {"ok": True, "broken_id": None, "checked": checked, "legacy_unchained": legacy}
