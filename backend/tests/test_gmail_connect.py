"""Connect your Gmail: the supplier-only filter, the backfill in batches, consent before sign-in, the admin switch,
and the 7-day re-sign-in message. Google is never called: the Gmail API reader is replaced. Synthetic mail only."""
import base64
import os
from email.message import EmailMessage
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents.a1_intake import gmail_sync, inbox, oauth
from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]


def _raw(sender: str, subject: str, body: str, attach: str | None = None) -> str:
    m = EmailMessage()
    m["From"], m["Subject"], m["Message-ID"] = sender, subject, f"<{abs(hash(subject))}@example.com>"
    m.set_content(body)
    if attach:
        m.add_attachment(b"%PDF-1.4 synthetic", maintype="application", subtype="pdf", filename=attach)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


MAIL = {
    "1": _raw("sales@acme-gensets.example", "Quotation for 500 kVA DG set", "Please find our offer attached.", "offer.pdf"),
    "2": _raw("news@shop.example", "Weekend sale", "Big discounts on shoes."),
    "3": _raw("no-reply@bank.example", "Your statement", "Your invoice and delivery are ready."),
    "4": _raw("friend@example.com", "Dinner?", "See you at 8."),
}


def _fake_api(pages: dict[str | None, dict]):
    def get(token, path, params=None):
        if path == "profile":
            return {"historyId": "900", "emailAddress": "buyer@example.com"}
        if path == "history":
            return {"history": [], "historyId": "901"}
        if path == "messages":
            return pages[(params or {}).get("pageToken")]
        return {"raw": MAIL[path.split("/")[1]]}
    return get


def test_supplier_filter_keeps_quotes_and_known_suppliers_only():
    keep = {"sender": "sales@acme.example", "subject": "Quotation", "body": "offer", "attachments": [("q.pdf", b"")]}
    assert gmail_sync.is_supplier_mail(keep, set())
    assert gmail_sync.is_supplier_mail({"sender": "a@known.example", "subject": "hello", "body": ""}, {"a@known.example"})
    assert gmail_sync.is_supplier_mail({"sender": "x@y.example", "subject": "Re: RFQ-DG-01", "body": ""}, set())
    assert not gmail_sync.is_supplier_mail({"sender": "friend@example.com", "subject": "Dinner", "body": "at 8"}, set())
    assert not gmail_sync.is_supplier_mail({"sender": "no-reply@bank.example", "subject": "invoice delivery", "body": ""}, set())
    assert not gmail_sync.is_supplier_mail({"sender": "x@y.example", "subject": "Our quote of the day", "body": ""}, set())


def test_search_query_narrows_to_supplier_mail_and_known_senders():
    q = gmail_sync.search_query(90, {"b@s.example", "a@s.example"})
    assert q.startswith("newer_than:90d -category:promotions -category:social")
    assert "quotation" in q and '"purchase order"' in q and "from:(a@s.example OR b@s.example)" in q


def test_backfill_reads_in_batches_and_keeps_supplier_mail_only(monkeypatch):
    monkeypatch.setattr(gmail_sync, "_get", _fake_api({None: {"messages": [{"id": "1"}, {"id": "2"}], "nextPageToken": "p2"},
                                                       "p2": {"messages": [{"id": "3"}, {"id": "4"}]}}))
    monkeypatch.setattr(gmail_sync, "known_senders", lambda db, uid: set())
    integ = SimpleNamespace(user_id="u1", cursor="900", config={"backfill": {"days": 30, "next": None, "done": False}})
    kept, cursor = gmail_sync.fetch(None, integ, "tok")
    assert [m["subject"] for m in kept] == ["Quotation for 500 kVA DG set"] and cursor == "901"
    assert integ.config["backfill"]["next"] == "p2" and not integ.config["backfill"]["done"]
    integ.cursor = cursor
    kept, _ = gmail_sync.fetch(None, integ, "tok")
    b = integ.config["backfill"]
    assert kept == [] and b["done"] and (b["looked"], b["kept"], b["skipped"]) == (4, 1, 3)
    assert gmail_sync.status(SimpleNamespace(status="connected", config=integ.config))["past_done"] is True


def test_start_state_reads_new_mail_from_now_and_queues_past_days(monkeypatch):
    monkeypatch.setattr(gmail_sync, "_get", _fake_api({}))
    cursor, state = gmail_sync.start_state("tok", 60)
    assert cursor == "900" and state["days"] == 60 and not state["done"]
    assert gmail_sync.start_state("tok", 0)[1]["done"]


def test_google_sign_out_after_seven_days_asks_to_reconnect(monkeypatch):
    def expired(db, integ):
        raise ValueError("reconnect: Google asked you to sign in again")
    monkeypatch.setattr(inbox, "_fetch", expired)
    integ = SimpleNamespace(provider="gmail", status="connected", config={}, user_id="u1", cursor=None)
    db = SimpleNamespace(commit=lambda: None)
    assert inbox._poll_one(db, integ) == 0
    assert integ.status == "error" and "every 7 days" in integ.config["last_error"]


def test_redirect_uri_defaults_to_this_server_with_https(monkeypatch):
    monkeypatch.setattr(oauth, "_env", lambda name: None)
    assert oauth.redirect_uri("gmail", "http://quvi.example.app/") == "https://quvi.example.app/api/v1/integrations/gmail/callback"
    assert oauth.redirect_uri("gmail", "http://localhost:8000/").startswith("http://localhost:8000/api/v1/")


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


@pytest.fixture()
def buyer():
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Gmail Buyer", "email": "gmail.buyer@example.com"})
        yield c


def test_connect_needs_the_admin_switch_consent_and_google_keys(admin, buyer):
    assert buyer.get("/api/v1/integrations/gmail").json()["feature_on"] is False
    assert buyer.post("/api/v1/integrations/gmail/connect", json={"agree": True}).status_code == 403
    assert admin.put("/api/v1/admin/config/features.gmail_connect", json={"value": True}).status_code == 200
    assert buyer.post("/api/v1/integrations/gmail/connect", json={"agree": False}).status_code == 422
    assert buyer.post("/api/v1/integrations/gmail/connect", json={"agree": True}).status_code == 501
    admin.put("/api/v1/admin/secrets/GOOGLE_CLIENT_ID", json={"value": "client-id-synthetic.apps.example"})
    admin.put("/api/v1/admin/secrets/GOOGLE_CLIENT_SECRET", json={"value": "synthetic-secret-1234"})
    r = buyer.post("/api/v1/integrations/gmail/connect", json={"agree": True})
    assert r.status_code == 200
    url = r.json()["authorize_url"]
    assert url.startswith("https://accounts.google.com/") and "gmail.readonly" in url and "client-id-synthetic" in url
    s = buyer.get("/api/v1/integrations/gmail").json()
    assert s["configured"] and "7 days" in s["personal_note"] and s["mailbox"] is None
    assert buyer.get("/api/v1/integrations/gmail/connect").status_code == 409     # the old one-click route needs consent now


def test_admin_setup_lists_activities_credit_and_gmail(admin):
    admin.put("/api/v1/admin/config/ai.credit_usd", json={"value": 5})
    admin.put("/api/v1/admin/config/ai.credit_since", json={"value": "2026-12-01"})
    d = admin.get("/api/v1/admin/ai/setup").json()
    keys = {a["key"]: a for a in d["activities"]}
    assert keys["a3"]["on"] is True and keys["a6"]["on"] is False and keys["a3"]["switch"] == "ai.use.a3"
    assert d["credit"]["credit_usd"] == 5 and d["credit"]["left_usd"] is not None and d["credit"]["billing_url"].startswith("https://")
    assert d["gmail"]["redirect_uri"].endswith("/api/v1/integrations/gmail/callback") and any(m["model"] for m in d["models"])
    assert admin.put("/api/v1/admin/config/ai.credit_since", json={"value": "yesterday"}).status_code == 422
