"""X-05: idempotent outbox for outgoing messages. A key derived from (kind, entity_id, version, purpose) is unique;
the worker claims, sends through a provider and marks sent; after a crash between send and mark it asks the provider
for the message first, so nothing is sent twice."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.conductor import outbox
from app.db import get_engine, init_db
from app.models import OutboxMessage

Session = sessionmaker(get_engine(), expire_on_commit=False)


class FakeMail:
    def __init__(self):
        self.sent: dict[str, dict] = {}

    def send(self, key, payload):
        mid = f"m-{len(self.sent) + 1}"
        self.sent[mid] = {"key": key, **payload}
        return mid

    def find(self, key):
        return next((mid for mid, m in self.sent.items() if m["key"] == key), None)


@pytest.fixture(autouse=True)
def _db():
    init_db()


def _email(n="1"):
    return {"to": f"vendor{n}@example.com", "subject": "Clarification", "body": "Q: freight? A: included."}


def test_key_is_derived_and_enqueue_is_idempotent():
    with Session() as db:
        k = outbox.message_key("email", "clar-1", 2, "clarification_answer")
        assert k == outbox.message_key("email", "clar-1", 2, "clarification_answer")
        assert k != outbox.message_key("email", "clar-1", 3, "clarification_answer")
        a = outbox.enqueue(db, "email", "clar-1", 2, "clarification_answer", _email())
        b = outbox.enqueue(db, "email", "clar-1", 2, "clarification_answer", _email())
        db.commit()
        assert a.id == b.id and a.idempotency_key == k
        assert len(db.scalars(select(OutboxMessage).where(OutboxMessage.idempotency_key == k)).all()) == 1


def test_worker_sends_once_and_marks_sent():
    mail = FakeMail()
    with Session() as db:
        m = outbox.enqueue(db, "email", "clar-2", 1, "clarification_answer", _email("2"))
        db.commit()
        assert outbox.run_message_worker(db, mail, ids=[m.id]) == 1
        assert outbox.run_message_worker(db, mail, ids=[m.id]) == 0
        db.refresh(m)
        assert m.status == "sent" and m.provider_message_id == "m-1" and m.sent_at and m.attempts == 1
    assert len(mail.sent) == 1


def test_crash_between_send_and_mark_never_sends_twice(monkeypatch):
    mail = FakeMail()
    with Session() as db:
        m = outbox.enqueue(db, "email", "clar-3", 1, "clarification_answer", _email("3"))
        db.commit()
        real = outbox._mark_sent

        def crash(*a, **k):
            raise SystemExit("worker killed")
        monkeypatch.setattr(outbox, "_mark_sent", crash)
        with pytest.raises(SystemExit):
            outbox.run_message_worker(db, mail, ids=[m.id])
        db.rollback()
        monkeypatch.setattr(outbox, "_mark_sent", real)
    with Session() as db:                                     # restart: a new session, the row is still claimed
        row = db.get(OutboxMessage, m.id)
        assert row.status == "claimed"
        assert outbox.run_message_worker(db, mail, ids=[m.id], reclaim_after_s=0) == 1
        db.refresh(row)
        assert row.status == "sent" and row.provider_message_id == "m-1"
    assert len(mail.sent) == 1                                 # exactly one email exists


def test_provider_error_is_retried_then_failed():
    class Broken(FakeMail):
        def send(self, key, payload):
            raise ConnectionError("smtp down")
    with Session() as db:
        m = outbox.enqueue(db, "email", "clar-4", 1, "clarification_answer", _email("4"))
        db.commit()
        for _ in range(outbox.MAX_MESSAGE_ATTEMPTS):
            outbox.run_message_worker(db, Broken(), ids=[m.id], reclaim_after_s=0)
        db.refresh(m)
        assert m.status == "failed" and "smtp down" in m.last_error and m.attempts == outbox.MAX_MESSAGE_ATTEMPTS


def test_default_provider_finds_its_own_file(tmp_path, monkeypatch):
    from app.notify import service
    monkeypatch.setattr(service, "OUTBOX", tmp_path)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    p = outbox.NotifyMailProvider()
    mid = p.send("k-1", _email())
    assert p.find("k-1") == mid and p.find("k-2") is None
    assert json.loads(next(tmp_path.glob("*.json")).read_text())["idempotency_key"] == "k-1"


def test_clarification_answer_goes_through_outbox():
    from app.main import app
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Outbox Tester", "email": "outbox.tester@example.com"})
        p = c.post("/api/v1/projects/demo").json()
        pkg = c.get(f"/api/v1/projects/{p['id']}/packages").json()[0]
        r = c.post(f"/api/v1/packages/{pkg['id']}/invites", json={
            "vendors": [{"name": "Vendor Outbox (synthetic)", "email": "vo@example.com"}],
            "deadline": "2030-01-01T00:00:00Z"})
        assert r.status_code == 200, r.text
        body = {"question": "Is freight included?", "answer": "Yes, freight to site is included.", "vendor": "Vendor Outbox (synthetic)"}
        cid = c.post(f"/api/v1/packages/{pkg['id']}/clarifications", json=body).json()["id"]
        with Session() as db:
            rows = db.scalars(select(OutboxMessage).where(OutboxMessage.idempotency_key.like(f"%{cid}%"))).all()
            assert len(rows) == 1 and rows[0].status == "sent" and rows[0].payload_json["to"] == "vo@example.com"
        c.patch(f"/api/v1/clarifications/{cid}", json={"answer": "Yes, freight to site is included.", "shared_with_all": False})
        with Session() as db:                                  # same answer again: same key, nothing new is sent
            assert len(db.scalars(select(OutboxMessage).where(OutboxMessage.idempotency_key.like(f"%{cid}%"))).all()) == 1
