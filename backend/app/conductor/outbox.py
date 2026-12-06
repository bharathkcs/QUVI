"""Transactional outbox + dispatcher (spec 8.3/8.4).

`emit()` writes an `outbox_events` row inside the caller's transaction. Dispatch:
- with CELERY_BROKER_URL set: after commit, a Celery task processes the event in a worker;
- otherwise: the event is processed in-process right away (inside a savepoint).
Either way `sweep()` (run by beat every minute) re-dispatches anything left `pending`
or stuck in `processing`, so a crash or restart resumes the chain. Handlers are
idempotent: an event is processed at most once (status check under row lock), and
each agent run inside a handler is keyed by (event id, agent)."""
from __future__ import annotations

import logging
import os
import time
import traceback
from datetime import date, timedelta
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Item, OutboxEvent, Package, Project, now

log = logging.getLogger("outbox")
MAX_ATTEMPTS = 3


def celery_enabled() -> bool:
    return bool(os.getenv("CELERY_BROKER_URL"))


def emit(db: Session, event: str, project: Project, **payload: Any) -> OutboxEvent:
    ev = OutboxEvent(event=event, project_id=project.id, payload=payload)
    db.add(ev)
    db.flush()
    if celery_enabled():
        pending = db.info.setdefault("outbox_after_commit", [])
        pending.append(ev.id)
    else:
        process(db, ev.id)
    return ev


@sa_event.listens_for(Session, "after_commit")
def _send_after_commit(session: Session) -> None:
    ids = session.info.pop("outbox_after_commit", [])
    if ids:
        from app.conductor.tasks import dispatch_event
        for i in ids:
            dispatch_event.delay(i)


def _item(db: Session, payload: dict[str, Any]) -> Item | None:
    return db.get(Item, payload["item_id"]) if payload.get("item_id") else None


def _need_item(db: Session, payload: dict[str, Any]) -> Item:
    """The event's item, for handlers that cannot run without one."""
    item = _item(db, payload)
    if item is None:
        raise LookupError(f"event payload names no existing item: {payload.get('item_id')!r}")
    return item


def _today(payload: dict[str, Any]) -> date | None:
    return date.fromisoformat(payload["today"]) if payload.get("today") else None


def _handlers() -> dict[str, Any]:
    from app.conductor import workflow as wf
    return {
        "BID_DEADLINE_PASSED": lambda db, p, pl: wf.on_bid_deadline_passed(db, p, db.get(Package, pl["package_id"]), actor=pl.get("actor", "beat")),
        "SUBMITTAL_REVIEWED": lambda db, p, pl: wf.on_lead_time_needed(db, p, _need_item(db, pl), today=_today(pl)),
        "AWARD_CONFIRMED": lambda db, p, pl: wf.on_lead_time_needed(db, p, _need_item(db, pl), today=_today(pl)),
        "LEAD_TIME_UPDATED": lambda db, p, pl: wf.on_risk_needed(db, p, _need_item(db, pl), today=_today(pl)),
        "SCHEDULE_UPDATED": lambda db, p, pl: wf.on_schedule_updated(db, p, _item(db, pl), pl),
        "SUBMITTAL_RECEIVED": lambda db, p, pl: wf.on_submittal_event(db, p, _item(db, pl), pl),
        "PROJECT_FILES_UPLOADED": lambda db, p, pl: wf.on_project_files_uploaded(db, p, pl),
        "USER_CORRECTION": lambda db, p, pl: wf.on_user_correction(db, p, pl),
        "WATCH_EVENT_CONFIRMED": lambda db, p, pl: wf.on_risk_needed(db, p, _need_item(db, pl)),
        "RISK_UPDATED": lambda db, p, pl: wf.on_risk_updated(db, p, _need_item(db, pl), pl),
    }


def process(db: Session, event_id: str) -> str:
    """Process one event idempotently inside a savepoint. Returns the final status."""
    q = select(OutboxEvent).where(OutboxEvent.id == event_id)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    ev = db.scalar(q)
    if ev is None or ev.status in ("done", "skipped"):
        return ev.status if ev else "missing"
    handler = _handlers().get(ev.event)
    project = db.get(Project, ev.project_id)
    if handler is None or project is None:
        ev.status, ev.processed_at, ev.error = "skipped", now(), "no handler" if handler is None else "project gone"
        db.flush()
        return ev.status
    ev.status, ev.attempts = "processing", ev.attempts + 1
    db.flush()
    from app.conductor.workflow import CURRENT_EVENT
    token = CURRENT_EVENT.set(ev.id)                         # agent runs inside are keyed by (event id, agent)
    try:
        with db.begin_nested():
            handler(db, project, ev.payload)
        ev.status, ev.processed_at, ev.error = "done", now(), None
    except Exception as e:                                  # readable error; retried by sweep() until MAX_ATTEMPTS
        log.warning("event %s %s failed: %s", ev.event, ev.id, e)
        ev.error = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"
        ev.status = "failed" if ev.attempts >= MAX_ATTEMPTS else "pending"
    finally:
        CURRENT_EVENT.reset(token)
    db.flush()
    return ev.status


def sweep(db: Session, stuck_after_s: int = 300) -> int:
    """Re-dispatch pending events and events stuck in processing (crash/restart recovery)."""
    cutoff = now() - timedelta(seconds=stuck_after_s)
    rows = list(db.scalars(select(OutboxEvent).where(
        (OutboxEvent.status == "pending") | ((OutboxEvent.status == "processing") & (OutboxEvent.created_at < cutoff)))
        .order_by(OutboxEvent.created_at).limit(200)))
    n = 0
    for ev in rows:
        if ev.status == "processing":
            ev.status = "pending"
        if celery_enabled():
            from app.conductor.tasks import dispatch_event
            dispatch_event.delay(ev.id)
        else:
            time.sleep(min(2 ** (ev.attempts - 1), 4) * 0.01 if ev.attempts else 0)   # gentle backoff in-process
            process(db, ev.id)
        n += 1
    db.commit()
    return n


# =========================================================================== X-05 idempotent outgoing messages
# Every outgoing email / follow-up / PO / webhook goes through `enqueue`, keyed by (kind, entity_id, version, purpose);
# the `outbox` table's UNIQUE idempotency_key means a message is queued once. `run_message_worker` claims a row,
# asks the provider whether that key was already delivered (crash between send and mark), sends only if not,
# then marks it sent. A crashed claim is picked up again after `reclaim_after_s` (measured from created_at: the
# table has no claimed_at column, and the provider lookup makes an early re-claim harmless).
import hashlib as _hashlib  # noqa: E402
import json as _json  # noqa: E402
from typing import Protocol  # noqa: E402

from sqlalchemy.exc import IntegrityError  # noqa: E402

from app.models import OutboxMessage  # noqa: E402

MAX_MESSAGE_ATTEMPTS = 3
RECLAIM_AFTER_S = 300
_KEY_MAX = 200


class MessageProvider(Protocol):
    def send(self, key: str, payload: dict[str, Any]) -> str: ...          # returns the provider message id

    def find(self, key: str) -> str | None: ...                  # message id already delivered for this key, if known


class NotifyMailProvider:
    """Email through app.notify. Without SMTP the message is a JSON file in the notify outbox that carries the key,
    so `find` can look it up; through SMTP there is nothing to query and `find` returns None."""

    def send(self, key: str, payload: dict[str, Any]) -> str:
        from app.notify import service
        if not os.getenv("SMTP_HOST"):
            rec = service._outbox("email", {"to": payload["to"], "subject": payload["subject"], "body": payload["body"],
                                            "idempotency_key": key})
            return str(rec["id"])
        service.send_email(payload["to"], payload["subject"], payload["body"])
        return f"smtp:{key}"

    def find(self, key: str) -> str | None:
        from app.notify import service
        if os.getenv("SMTP_HOST") or not service.OUTBOX.exists():
            return None
        for f in service.OUTBOX.glob("*_email_*.json"):
            try:
                rec = _json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if rec.get("idempotency_key") == key:
                found = rec.get("id")
                return str(found) if found is not None else None
        return None


def default_provider() -> MessageProvider:
    return NotifyMailProvider()


def message_key(kind: str, entity_id: str, version: str, purpose: str) -> str:
    key = f"{kind}:{purpose}:{entity_id}:v{version}"
    if len(key) > _KEY_MAX:
        key = f"{kind}:{purpose}:sha256:{_hashlib.sha256(key.encode()).hexdigest()}"
    return key


def enqueue(db: Session, kind: str, entity_id: str, version: str, purpose: str, payload: dict[str, Any]) -> OutboxMessage:
    """Queue a message once. The same (kind, entity_id, version, purpose) returns the existing row."""
    key = message_key(kind, entity_id, version, purpose)
    existing = db.scalar(select(OutboxMessage).where(OutboxMessage.idempotency_key == key))
    if existing is not None:
        return existing
    row = OutboxMessage(idempotency_key=key, kind=kind, payload_json=dict(payload), status="pending")
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:                                       # a concurrent enqueue won the race
        winner = db.scalar(select(OutboxMessage).where(OutboxMessage.idempotency_key == key))
        if winner is None:
            raise
        return winner
    return row


def _mark_sent(db: Session, row: OutboxMessage, message_id: str) -> None:
    row.status, row.provider_message_id, row.sent_at, row.last_error = "sent", message_id, now(), None
    db.commit()


def _claimable(db: Session, ids: list[str] | None, reclaim_after_s: int, limit: int) -> list[OutboxMessage]:
    cutoff = now() - timedelta(seconds=reclaim_after_s)
    q = select(OutboxMessage).where((OutboxMessage.status == "pending")
                                    | ((OutboxMessage.status == "claimed") & (OutboxMessage.created_at <= cutoff)))
    if ids is not None:
        q = q.where(OutboxMessage.id.in_(ids))
    q = q.order_by(OutboxMessage.created_at).limit(limit)
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    return list(db.scalars(q))


def run_message_worker(db: Session, provider: MessageProvider | None = None, ids: list[str] | None = None,
                       reclaim_after_s: int = RECLAIM_AFTER_S, limit: int = 100) -> int:
    """Deliver claimable messages. Returns how many were marked sent. Commits the session per message."""
    provider = provider or default_provider()
    sent = 0
    for row in _claimable(db, ids, reclaim_after_s, limit):
        row.status, row.attempts = "claimed", row.attempts + 1
        db.commit()
        try:
            mid = provider.find(row.idempotency_key)             # delivered before a crash? then never send again
            if mid is None:
                mid = provider.send(row.idempotency_key, row.payload_json)
        except Exception as e:                                   # provider failure: retried until MAX_MESSAGE_ATTEMPTS
            log.warning("outbox message %s failed: %s", row.idempotency_key, e)
            row.last_error = f"{type(e).__name__}: {e}"
            row.status = "failed" if row.attempts >= MAX_MESSAGE_ATTEMPTS else "pending"
            db.commit()
            continue
        _mark_sent(db, row, mid)
        sent += 1
    return sent


def answer_version(text: str | None) -> str:
    """Version for content-keyed messages: the same text gives the same key (no resend), an edit gives a new one."""
    return _hashlib.sha256((text or "").encode()).hexdigest()[:16]
