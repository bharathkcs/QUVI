"""A1 Step 6: content-hash dedupe (A1-02), XLSX bids + unparsed-type warnings (A1-03), OCR confidence carried (A1-04),
RFQ collection form in the portal (A1-05), order confirmation / follow-ups in the vendor's language via the outbox (A1-06).
Synthetic data only."""
import io
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import services
from app.agents.a1_intake import messages
from app.agents.a1_intake.dedupe import content_hash
from app.agents.a1_intake.tokens import new_token
from app.api.routes_items import process_email
from app.db import get_engine, init_db
from app.main import app
from app.models import Bid, Invite, OutboxMessage, Package, Project, User
from app.parsing.pdf import Line, Page, ParsedDocument
from tests.test_xlsx import make_xlsx

Session = sessionmaker(get_engine(), expire_on_commit=False)


def _pdf(lines: list[str]) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i, t in enumerate(lines):
        c.drawString(72, 750 - 20 * i, t)
    c.save()
    return buf.getvalue()


def _setup(db, vendor="Vendor R (synthetic)", email="bids@vendor-r.example", spec_lines=None):
    u = User(name="A1 step6", email=f"a1s6{os.urandom(4).hex()}@example.com")
    db.add(u)
    db.flush()
    p = Project(name="A1 step 6 (SYNTHETIC)", created_by=u.id)
    db.add(p)
    db.flush()
    code = f"PNL-{os.urandom(2).hex().upper()}"
    pkg = Package(project_id=p.id, code=code, rfq_ref=f"RFQ-{code}", title="LV panels", category="switchgear", status="open",
                  deadline=datetime.now(timezone.utc) + timedelta(days=3))
    db.add(pkg)
    db.flush()
    tok, h = new_token()
    db.add(Invite(package_id=pkg.id, vendor_name=vendor, email=email, token_hash=h))
    if spec_lines:
        services.ingest_document(db, p, "spec", f"spec_{code}.pdf", _pdf(spec_lines + [os.urandom(4).hex()]), package=pkg)
    db.flush()
    return p, pkg, tok


def _mail(pkg, mid=None, body="Please find our offer."):
    return {"provider": "upload", "provider_message_id": mid or os.urandom(6).hex(), "sender": "bids@vendor-r.example",
            "subject": f"Offer {pkg.rfq_ref}", "body": body}


# ------------------------------------------------------------------ A1-02
def test_content_hash_normalises_pdf_metadata_and_order():
    a = b"%PDF-1.4\n/CreationDate (D:20261201) /ModDate (D:20261201) /ID [<aa><bb>]\nbody\r\n"
    b = b"%PDF-1.4\n/CreationDate (D:20261205) /ModDate (D:20261206) /ID [<cc><dd>]\nbody\n"
    assert content_hash([("x.pdf", a)]) == content_hash([("y.pdf", b)])
    assert content_hash([("1.pdf", a), ("2.csv", b"q,1\n")]) == content_hash([("2.csv", b"q,1\n"), ("1.pdf", a)])
    assert content_hash([("x.pdf", a)]) != content_hash([("x.pdf", a.replace(b"body", b"other"))])


def test_identical_resent_attachment_links_to_existing_version():
    init_db()
    with Session() as db:
        p, pkg, _ = _setup(db)
        att = [("offer.pdf", _pdf([f"Offer for {pkg.code} (synthetic) {os.urandom(4).hex()}", "Grand total: INR 12,00,000"]))]
        first = process_email(db, p, _mail(pkg), att)
        again = process_email(db, p, _mail(pkg, body="Re-sending, in case you missed it."), att)
        bids = list(db.scalars(select(Bid).where(Bid.package_id == pkg.id)))
        assert first["status"] == "matched" and len(bids) == 1 and bids[0].version == 1
        assert bids[0].content_hash and len(bids[0].content_hash) == 64
        assert again["resent_of"]["version"] == 1 and again["resent_of"]["note"].startswith("re-sent on ")
        assert len(bids[0].resent_at) == 1
        changed = [("offer.pdf", _pdf([f"Revised offer {pkg.code} {os.urandom(4).hex()}", "Grand total: INR 11,00,000"]))]
        process_email(db, p, _mail(pkg), changed)
        assert sorted(b.version for b in db.scalars(select(Bid).where(Bid.package_id == pkg.id))) == [1, 2]


# ------------------------------------------------------------------ A1-03
def test_xlsx_email_bid_is_ingested_and_unparsed_types_warned():
    init_db()
    with Session() as db:
        p, pkg, _ = _setup(db)
        rows = [f'<row r="1"><c r="A1" t="inlineStr"><is><t>Quotation {os.urandom(3).hex()} (synthetic)</t></is></c></row>',
                '<row r="2"><c r="A2" t="inlineStr"><is><t>Total price: INR 4,00,00,000</t></is></c></row>']
        png = b"\x89PNG\r\n\x1a\n" + os.urandom(32)
        out = process_email(db, p, _mail(pkg), [("prices.xlsx", make_xlsx({"Bid": rows})), ("photo.png", png)])
        assert out["status"] == "matched"
        assert [w["file"] for w in out["warnings"]] == ["photo.png"] and "not read" in out["warnings"][0]["message"]
        bid = db.scalar(select(Bid).where(Bid.package_id == pkg.id))
        from app.models import Document
        docs = [db.get(Document, i) for i in bid.document_ids]
        x = next(d for d in docs if d.filename == "prices.xlsx")
        assert x.kind == "bid" and x.pages == 1
        parsed = services.load_parsed(x)
        assert parsed.cells[1]["ref"] == "Bid!A2" and parsed.clean_lines()[1].source == "xlsx"


def test_unsafe_xlsx_is_rejected_not_crashing():
    init_db()
    with Session() as db:
        p, pkg, _ = _setup(db)
        bad = make_xlsx({"S": []}, extra=[("xl/sharedStrings.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "e">]><sst/>')])
        out = process_email(db, p, _mail(pkg), [("bad.xlsx", bad)])
        assert "rejected" in out and "xlsx" in out["rejected"].lower()


# ------------------------------------------------------------------ A1-04 (done in A3-09; verified here)
def test_ocr_confidence_carried_through_joined_lines():
    a = Line(1, 1, "Lump sum price:", (0, 0, 10, 1), source="ocr", ocr_confidence=0.91)
    b = Line(1, 2, "INR 4,00,00,000", (0, 1, 10, 2), source="ocr", ocr_confidence=0.62)
    doc = ParsedDocument("scan_SYNTHETIC.pdf", "0" * 64, [Page(1, [a, b], ocr=True)])
    (j,) = doc.logical_lines()
    assert j.source == "ocr" and j.ocr_confidence == 0.62 and doc.pages[0].ocr_confidence == 0.62 and doc.ocr_pages == [1]


# ------------------------------------------------------------------ A1-05
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


SPEC = ["Item 1: VCB panel, 10 nos", "Item 2: Bus duct, 40 m"]


def test_portal_prefills_boq_and_requires_every_scope_line(client):
    init_db()
    with Session() as db:
        _, pkg, tok = _setup(db, spec_lines=SPEC)
        db.commit()
    info = client.get(f"/api/v1/portal/{tok}").json()
    assert [b["item_no"] for b in info["boq_lines"]] == [1, 2] and info["boq_lines"][0]["qty"] == 10
    assert info["scope_lines"] and "language_options" in info
    import json
    base = {"legal_name": "Vendor R (synthetic)", "contact_person": "R", "phone": "1", "total_price": "1500000",
            "delivery_weeks": "20", "validity_days": "90", "preferred_language": "ta"}
    lines = [{"item_no": 1, "price": 100000, "lead_time_weeks": 20, "basis": "FOR site"},
             {"item_no": 2, "price": 500, "lead_time_weeks": 18, "basis": "Ex-works"}]
    partial = {info["scope_lines"][0]["code"]: {"treatment": "included"}}
    r = client.post(f"/api/v1/portal/{tok}/submit", data=base | {"lines": json.dumps(lines), "scope": json.dumps(partial)})
    assert r.status_code == 422 and "every scope line" in r.json()["detail"].lower()
    full = {s["code"]: {"treatment": "included"} for s in info["scope_lines"]}
    r = client.post(f"/api/v1/portal/{tok}/submit", data=base | {"lines": json.dumps(lines[:1]), "scope": json.dumps(full)})
    assert r.status_code == 422 and "item 2" in r.json()["detail"].lower()
    bad = [dict(lines[0], price=-1), lines[1]]
    r = client.post(f"/api/v1/portal/{tok}/submit", data=base | {"lines": json.dumps(bad), "scope": json.dumps(full)})
    assert r.status_code == 422
    r = client.post(f"/api/v1/portal/{tok}/submit", data=base | {"lines": json.dumps(lines), "scope": json.dumps(full)})
    assert r.status_code == 200, r.text
    with Session() as db:
        bid = db.scalar(select(Bid).join(Package, Bid.package_id == Package.id).where(Package.code == pkg.code))
        assert bid.form["lines"][1]["basis"] == "Ex-works" and bid.form["preferred_language"] == "ta"


def test_portal_old_form_still_accepted(client):
    init_db()
    with Session() as db:
        _, _, tok = _setup(db, spec_lines=SPEC)
        db.commit()
    r = client.post(f"/api/v1/portal/{tok}/submit", data={"legal_name": "Vendor R (synthetic)", "contact_person": "R", "phone": "1",
                                                          "total_price": "1500000", "delivery_weeks": "20", "validity_days": "90"})
    assert r.status_code == 200


# ------------------------------------------------------------------ A1-06
@pytest.mark.parametrize("lang,needle", [("en", "Order confirmation"), ("hi", "आदेश"), ("ta", "ஆணை")])
def test_order_confirmation_in_vendor_language_through_outbox(lang, needle):
    init_db()
    with Session() as db:
        p, pkg, _ = _setup(db)
        db.add(Bid(package_id=pkg.id, vendor_name="Vendor R (synthetic)", source="portal", version=1, receipt_no="R1",
                   form={"preferred_language": lang}))
        db.flush()
        m1 = messages.queue_order_confirmation(db, pkg, "Vendor R (synthetic)")
        m2 = messages.queue_order_confirmation(db, pkg, "Vendor R (synthetic)")
        assert m1.id == m2.id                                                   # idempotent (X-05)
        assert m1.payload_json["to"] == "bids@vendor-r.example" and m1.payload_json["language"] == lang
        assert needle in m1.payload_json["subject"] + m1.payload_json["body"] and pkg.rfq_ref in m1.payload_json["body"]
        f1 = messages.queue_follow_up(db, pkg, "Vendor R (synthetic)", n=1)
        f2 = messages.queue_follow_up(db, pkg, "Vendor R (synthetic)", n=2)
        assert f1.id != f2.id and f1.payload_json["language"] == lang
        assert db.scalar(select(OutboxMessage).where(OutboxMessage.id == m1.id)).status == "pending"


def test_unknown_language_falls_back_to_english_and_no_email_returns_none():
    init_db()
    with Session() as db:
        _, pkg, _ = _setup(db)
        db.add(Bid(package_id=pkg.id, vendor_name="Vendor R (synthetic)", source="portal", version=1, receipt_no="R1",
                   form={"preferred_language": "xx"}))
        db.flush()
        assert messages.queue_order_confirmation(db, pkg, "Vendor R (synthetic)").payload_json["language"] == "en"
        assert messages.queue_order_confirmation(db, pkg, "Nobody (synthetic)") is None


def test_award_queues_order_confirmation_once():
    from app.conductor import workflow
    init_db()
    with Session() as db:
        p, pkg, _ = _setup(db)
        db.add(Bid(package_id=pkg.id, vendor_name="Vendor R (synthetic)", source="portal", version=1, receipt_no="R1",
                   form={"preferred_language": "hi"}))
        db.flush()
        user = db.get(User, p.created_by)
        workflow.on_award_confirmed(db, p, pkg, "Vendor R (synthetic)", None, user)
        workflow.on_award_confirmed(db, p, pkg, "Vendor R (synthetic)", None, user)
        rows = list(db.scalars(select(OutboxMessage).where(OutboxMessage.kind == "email",
                                                           OutboxMessage.idempotency_key.contains(pkg.id))))
        assert len(rows) == 1 and rows[0].payload_json["language"] == "hi"


def test_portal_xlsx_bid_and_unparsed_warning(client):
    init_db()
    with Session() as db:
        _, _, tok = _setup(db, spec_lines=SPEC)
        db.commit()
    rows = [f'<row r="1"><c r="A1" t="inlineStr"><is><t>Total price: INR 15,00,000 {os.urandom(3).hex()}</t></is></c></row>']
    png = b"\x89PNG\r\n\x1a\n" + os.urandom(32)
    r = client.post(f"/api/v1/portal/{tok}/submit", data={"legal_name": "Vendor R (synthetic)", "contact_person": "R", "phone": "1",
                                                          "total_price": "1500000", "delivery_weeks": "20", "validity_days": "90"},
                    files=[("files", ("prices.xlsx", make_xlsx({"Bid": rows}), "application/octet-stream")),
                           ("files", ("site.png", png, "image/png"))])
    assert r.status_code == 200, r.text
    assert [w["file"] for w in r.json()["warnings"]] == ["site.png"]
    bad = make_xlsx({"S": []}, extra=[("../evil.xml", "x")])
    r = client.post(f"/api/v1/portal/{tok}/submit", data={"legal_name": "Vendor R (synthetic)", "contact_person": "R", "phone": "1",
                                                          "total_price": "1500000", "delivery_weeks": "20", "validity_days": "90"},
                    files=[("files", ("evil.xlsx", bad, "application/octet-stream"))])
    assert r.status_code == 422


def test_portal_rejects_malformed_scope_and_language(client):
    init_db()
    with Session() as db:
        _, _, tok = _setup(db, spec_lines=SPEC)
        db.commit()
    base = {"legal_name": "Vendor R (synthetic)", "contact_person": "R", "phone": "1", "total_price": "1", "delivery_weeks": "1",
            "validity_days": "1"}
    assert client.post(f"/api/v1/portal/{tok}/submit", data=base | {"scope": "[1, 2]"}).status_code == 422
    assert client.post(f"/api/v1/portal/{tok}/submit", data=base | {"scope": '{"x": "included"}'}).status_code == 422
    assert client.post(f"/api/v1/portal/{tok}/submit", data=base | {"preferred_language": "fr"}).status_code == 422
    assert client.post(f"/api/v1/portal/{tok}/submit", data=base | {"lines": "{not json"}).status_code == 422
