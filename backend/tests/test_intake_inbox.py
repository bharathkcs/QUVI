"""Step 2 (TRACK03 gap plan): email intake end to end with a fake IMAP mailbox.

Three emails (with the package reference, without any reference, a ZIP from an invited supplier) -> 2 bids filed and
1 triage question in ONE project; a second poll adds nothing; a supplier's reply to a clarification answers it; a
mailbox connected by a project member serves that project; the Intake inbox lists, assigns and ignores emails."""
from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage as MimeMessage
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.agents.a1_intake import mail_providers
from app.config import REPO_ROOT
from app.db import get_engine
from app.main import app, poll_mailboxes
from app.models import Bid, Clarification, Decision, EmailMessage, Package, Project

PDF = (REPO_ROOT / "sample_docs" / "bid_vendor_A.pdf").read_bytes()
PDF_B = (REPO_ROOT / "sample_docs" / "bid_vendor_B.pdf").read_bytes()
SUPPLIER = "sales@emerald-xfmr.example"
ZIP_SUPPLIER = "bids@utb-xfmr.example"


def _session() -> Any:
    return sessionmaker(get_engine(), expire_on_commit=False)()


def _zip(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


def _msg(uid: int, sender: str, subject: str, body: str, atts: list[tuple[str, bytes]], mid: str) -> dict[str, Any]:
    return {"provider_message_id": f"imap:{uid}", "message_id": mid, "sender": sender, "subject": subject, "body": body,
            "attachments": atts, "received_at": None}


class FakeBox:
    """Stands in for IMAPProvider.fetch_since: returns every message above the cursor, like a real IMAP UID search."""
    messages: list[dict[str, Any]] = []

    def fetch(self, last_uid: int) -> tuple[list[dict[str, Any]], int]:
        new = [m for m in self.messages if int(m["provider_message_id"].split(":")[1]) > last_uid]
        return new, max([int(m["provider_message_id"].split(":")[1]) for m in new], default=last_uid)


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> FakeBox:
    fake = FakeBox()
    fake.messages = []
    monkeypatch.setattr(mail_providers.IMAPProvider, "latest_uid", lambda self: 0)
    monkeypatch.setattr(mail_providers.IMAPProvider, "fetch_since", lambda self, last: fake.fetch(last))
    monkeypatch.setenv("JOBS_RUNNER", "inline")
    return fake


def _client(email: str) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    c.post("/api/v1/identify", json={"name": email.split("@")[0], "email": email})
    return c


@pytest.fixture
def buyer(box: FakeBox) -> Iterator[dict[str, Any]]:
    email = f"buyer-{datetime.now().timestamp()}@example.com"
    c = _client(email)
    older = c.post("/api/v1/projects", json={"name": "Older project", "site_city": "Austin"}).json()
    p = c.post("/api/v1/projects", json={"name": "Transformer job", "site_city": "Austin"}).json()
    with _session() as db:      # Windows clocks tick every ~15 ms: make "older" really older, or the newest-first order ties
        db.get(Project, older["id"]).created_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    pk = c.post(f"/api/v1/projects/{p['id']}/packages", json={"code": "TRF-01", "title": "Pad-mount transformer"}).json()
    deadline = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    c.post(f"/api/v1/packages/{pk['id']}/invites", json={"deadline": deadline, "vendors": [
        {"name": "Emerald Transformer", "email": SUPPLIER}, {"name": "UTB Transformers", "email": ZIP_SUPPLIER}]})
    r = c.post("/api/v1/integrations/imap", json={"host": "imap.gmail.com", "user": email, "password": "app-pass-123"})
    assert r.status_code == 200, r.text
    yield {"c": c, "project": p, "older": older, "package": pk}
    c.__exit__(None, None, None)


def _poll() -> int:
    with _session() as db:
        return poll_mailboxes(db)


def _three(box: FakeBox) -> None:
    box.messages = [
        _msg(1, SUPPLIER, "Quote for RFQ-TRF-01", "Please find our quote attached.", [("emerald.pdf", PDF)], "<a1@emerald>"),
        _msg(2, "someone@unknown.example", "Our offer", "Price attached.", [("offer.pdf", PDF_B)], "<b2@unknown>"),
        _msg(3, ZIP_SUPPLIER, "Bid documents", "Zipped bid.", [("bid.zip", _zip("utb.pdf", PDF_B)), ("notes.eml", b"From: x\r\n\r\nhi")],
             "<c3@utb>"),
    ]


def test_three_emails_file_two_bids_and_ask_one_question(buyer: dict[str, Any], box: FakeBox) -> None:
    # Arrange
    _three(box)
    # Act
    _poll()
    # Assert
    pid = buyer["package"]["id"]
    with _session() as db:
        bids = list(db.scalars(select(Bid).where(Bid.package_id == pid)))
        assert {b.vendor_name for b in bids} == {"Emerald Transformer", "UTB Transformers"}
        emails = list(db.scalars(select(EmailMessage).where(EmailMessage.project_id.in_([buyer["project"]["id"], buyer["older"]["id"]]))))
        assert len(emails) == 3                                             # each email recorded once, not once per project
        unmatched = [e for e in emails if e.status == "needs_user"]
        assert len(unmatched) == 1 and unmatched[0].project_id == buyer["project"]["id"]   # most recent active project
        both = [buyer["project"]["id"], buyer["older"]["id"]]
        questions = db.scalar(select(func.count()).select_from(Decision).where(Decision.decision_type == "email_match",
                                                                               Decision.project_id.in_(both)))
        assert questions == 1
        zipped = next(e for e in emails if e.sender == ZIP_SUPPLIER)
        names = {a["name"]: a["read"] for a in zipped.attachments or []}
        assert names.get("utb.pdf") is True and names.get("notes.eml") is not None   # nothing silently dropped


def test_a_second_poll_adds_no_duplicates(buyer: dict[str, Any], box: FakeBox) -> None:
    _three(box)
    _poll()
    with _session() as db:
        integ_cursor_reset = db.execute(select(func.count()).select_from(Bid).where(Bid.package_id == buyer["package"]["id"])).scalar()
    # the cursor is lost (restart, reconnect) and the same three messages come again under new UIDs
    for i, m in enumerate(box.messages):
        m["provider_message_id"] = f"imap:{10 + i}"
    _poll()
    with _session() as db:
        assert db.scalar(select(func.count()).select_from(Bid).where(Bid.package_id == buyer["package"]["id"])) == integ_cursor_reset
        assert db.scalar(select(func.count()).select_from(EmailMessage).where(EmailMessage.project_id == buyer["project"]["id"])) == 3


def test_a_reply_to_a_clarification_answers_it(buyer: dict[str, Any], box: FakeBox) -> None:
    c, pk = buyer["c"], buyer["package"]
    r = c.post(f"/api/v1/packages/{pk['id']}/clarifications", json={"question": "Is freight included?", "shared_with_all": True})
    assert r.status_code == 201, r.text
    box.messages = [_msg(5, SUPPLIER, "Re: RFQ-TRF-01 question from the buyer", "Yes, freight to site is included.\n\n> Is freight included?",
                         [], "<r5@emerald>")]
    _poll()
    with _session() as db:
        q = db.scalar(select(Clarification).where(Clarification.package_id == pk["id"]))
        assert q is not None and q.answer and "freight to site is included" in q.answer and "> Is freight" not in q.answer
        em = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id.like("%r5@emerald%")))
        assert em is not None and em.status == "reply"


def test_a_members_mailbox_serves_the_project(buyer: dict[str, Any], box: FakeBox) -> None:
    owner, p = buyer["c"], buyer["project"]
    member_email = f"member-{datetime.now().timestamp()}@example.com"
    m = _client(member_email)
    from app.models import Integration, ProjectMember, User
    with _session() as db:
        uid = db.scalar(select(User.id).where(User.email == member_email))
        db.add(ProjectMember(project_id=p["id"], user_id=uid, role="approver"))
        for integ in db.scalars(select(Integration).where(Integration.provider == "imap")):
            db.delete(integ)                     # only the member's mailbox is connected
        db.commit()
    assert owner is not None
    assert m.post("/api/v1/integrations/imap", json={"host": "imap.gmail.com", "user": member_email, "password": "x-pass"}).status_code == 200
    box.messages = [_msg(7, SUPPLIER, "RFQ-TRF-01 quote", "attached", [("q.pdf", PDF)], "<m7@emerald>")]
    _poll()
    with _session() as db:
        assert db.scalar(select(Bid).where(Bid.package_id == buyer["package"]["id"], Bid.source == "email")) is not None
    m.__exit__(None, None, None)


def test_inbox_lists_assigns_and_ignores(buyer: dict[str, Any], box: FakeBox) -> None:
    c, p, pk = buyer["c"], buyer["project"], buyer["package"]
    box.messages = [_msg(8, "a@stranger.example", "Offer one", "attached", [("one.pdf", PDF)], "<x8@s>"),
                    _msg(9, "b@stranger.example", "Offer two", "attached", [("two.pdf", PDF_B)], "<x9@s>")]
    _poll()
    rows = c.get(f"/api/v1/projects/{p['id']}/emails").json()
    asked = [r for r in rows if r["status"] == "needs_answer"]
    assert len(asked) == 2 and asked[0]["attachments"][0]["read"] is True
    first, second = asked
    r = c.post(f"/api/v1/emails/{first['id']}/assign", json={"package_id": pk["id"], "vendor_name": "Stranger Electric"})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/v1/emails/{second['id']}/ignore").status_code == 200
    after = {r["id"]: r["status"] for r in c.get(f"/api/v1/projects/{p['id']}/emails").json()}
    assert after[first["id"]] == "filed" and after[second["id"]] == "ignored"
    with _session() as db:
        assert db.scalar(select(Bid).where(Bid.package_id == pk["id"], Bid.vendor_name == "Stranger Electric")) is not None
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Other", "email": "other-inbox@example.com"})
        assert other.post(f"/api/v1/emails/{second['id']}/ignore").status_code == 404


def test_connections_show_last_check_and_count(buyer: dict[str, Any], box: FakeBox) -> None:
    _three(box)
    _poll()
    st = buyer["c"].get("/api/v1/integrations").json()["imap_status"]
    assert st["last_checked_at"] and st["last_read"] == 3 and st["error"] is None


def test_a_bad_password_asks_to_reconnect(buyer: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Any, last: int) -> Any:
        import imaplib
        raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
    monkeypatch.setattr(mail_providers.IMAPProvider, "fetch_since", refuse)
    _poll()
    st = buyer["c"].get("/api/v1/integrations").json()["imap_status"]
    assert st["error"] and "Reconnect" in st["error"]


def test_parse_rfc822_keeps_the_message_id() -> None:
    msg = MimeMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "a@b.example", "RFQ-X-1", "<unique-1@b.example>"
    msg.set_content("hello")
    out = mail_providers._parse_rfc822(msg.as_bytes(), "imap:1")
    assert out["message_id"] == "<unique-1@b.example>"


def test_package_code_is_unchanged_after_filing(buyer: dict[str, Any], box: FakeBox) -> None:
    _three(box)
    _poll()
    with _session() as db:
        assert db.scalar(select(Package.code).where(Package.id == buyer["package"]["id"])) == "TRF-01"
