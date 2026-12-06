"""W11: debarment import and NOT_CHECKED, certificate reminders, OCR/upload warnings, A6 provider failures and health,
risk payload why-chain, evidence document ids, per-request replay mode, honest MCP invites, xlsx bid sample."""
import json
import uuid
from datetime import date, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import models as M
from app.config import REPO_ROOT, get_settings
from app.conductor import workflow
from app.db import get_engine
from app.main import app


@pytest.fixture
def demo():
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Asha W11", "email": f"w11-{uuid.uuid4().hex[:6]}@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects/demo").json()["id"]
        yield c, pid


# ------------------------------------------------------------------ A2 debarment
def test_debarment_csv_validation_names_the_line():
    from fastapi import HTTPException

    from app.api.routes_w11 import validate_debarment_csv
    rows = validate_debarment_csv(b"name,source,date\nAcme Ltd,GeM,2026-01-01\n")
    assert rows[0]["name"] == "Acme Ltd"
    for bad, msg in ((b"name,date\nA,2026\n", "Missing column"), (b"name,source,date\nA,,2026\n", "Line 2"), (b"name,source,date\n", "no rows")):
        with pytest.raises(HTTPException, match=msg):
            validate_debarment_csv(bad)


def test_debarment_status_not_checked_then_loaded_after_admin_import(tmp_path, monkeypatch, demo):
    c, _ = demo
    monkeypatch.setenv("DEBARMENT_LISTS_DIR", str(tmp_path))
    assert c.get("/api/v1/debarment").json()["status"] == "NOT_CHECKED"
    monkeypatch.setattr(get_settings(), "admin_emails", "")
    csv = b"name,source,date,gstin\nBad Vendor Pvt Ltd,Public list,2026-01-01,\n"
    r = c.post("/api/v1/debarment/import", files={"file": ("list.csv", csv, "text/csv")})
    assert r.status_code == 403
    email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    c.post("/api/v1/identify", json={"name": "Admin W11", "email": email})
    monkeypatch.setattr(get_settings(), "admin_emails", email)
    r = c.post("/api/v1/debarment/import", files={"file": ("list.csv", csv, "text/csv")})
    assert r.status_code == 200 and r.json()["status"] == "LOADED" and r.json()["imported"] == 1


# ------------------------------------------------------------------ A2 certificate reminders
def test_certificate_reminders_queue_once_per_expiry():
    from app.conductor.reminders import queue_certificate_reminders
    with sessionmaker(get_engine())() as db, TestClient(app) as c:
        email = f"cert-{uuid.uuid4().hex[:6]}@example.com"
        c.post("/api/v1/identify", json={"name": "Cert Owner", "email": email})
        pid = c.post("/api/v1/projects", json={"name": "Cert project"}).json()["id"]
        v = M.Vendor(project_id=pid, name="Cert Vendor")
        db.add(v)
        db.flush()
        today = date(2026, 12, 5)
        db.add_all([M.Certificate(vendor_id=v.id, kind="iso", number="ISO-1", valid_to=today + timedelta(days=10)),
                    M.Certificate(vendor_id=v.id, kind="bis", valid_to=today + timedelta(days=400))])
        db.commit()
        assert queue_certificate_reminders(db, today) == 1
        assert queue_certificate_reminders(db, today) == 0
        msg = db.scalar(select(M.OutboxMessage).where(M.OutboxMessage.idempotency_key.like("email:certificate_expiry:certificate:%")))
        assert msg.payload_json["to"] == email and "expires in 10 day" in msg.payload_json["subject"]
        db.commit()


# ------------------------------------------------------------------ A1 OCR and attachment warnings
def test_low_confidence_pages_listed_with_message():
    from app.parsing.pdf import Line, Page, ParsedDocument
    from app.services import low_confidence_pages
    good = Page(1, [Line(1, 1, "ok", (0, 0, 1, 1), None, source="ocr", ocr_confidence=0.95)], ocr=True)
    weak = Page(3, [Line(3, 1, "x", (0, 0, 1, 1), None, source="ocr", ocr_confidence=0.55)], ocr=True)
    out = low_confidence_pages(ParsedDocument("a.pdf", "0" * 64, [good, weak]))
    assert [x["page"] for x in out] == [3] and "Page 3" in out[0]["message"] and "55%" in out[0]["message"]


def test_upload_reports_unrecognised_csv_and_ocr_fields(demo):
    c, pid = demo
    r = c.post(f"/api/v1/projects/{pid}/files", files=[("files", ("notes.csv", b"a,b\n1,2\n", "text/csv"))])
    up = r.json()["uploaded"][0]
    assert up["kind"] == "other" and up["warnings"] and up["ocr_low_confidence_pages"] == []


def test_unknown_attachment_types_are_warned():
    from app.agents.a1_intake.files import SafeFile, unparsed_warnings
    w = unparsed_warnings([SafeFile("a.docx", b"", "docx"), SafeFile("b.pdf", b"", "pdf")])
    assert [x["file"] for x in w] == ["a.docx"] and "by hand" in w[0]["message"]


# ------------------------------------------------------------------ A6 failures and health
class _Boom:
    name = "boom"

    def fetch(self, aliases, since):
        raise RuntimeError("feed unreachable")


def test_provider_failure_is_surfaced_and_health_endpoint_reports_it(demo):
    c, pid = demo
    with sessionmaker(get_engine())() as db:
        p = db.get(M.Project, pid)
        env = workflow.on_watch_poll(db, p, providers=[_Boom()], trigger="user")
        db.commit()
    assert env.result["provider_failures"][0]["provider"] == "boom" and "failed" in env.summary
    h = c.get("/api/v1/watch/sources/health").json()
    boom = next(s for s in h["sources"] if s["provider"] == "boom")
    assert h["any_failing"] and boom["ok"] is False and boom["consecutive_failures"] >= 1 and "unreachable" in boom["last_error"]


def test_risk_payload_carries_world_version_and_why_events(demo):
    c, pid = demo
    items = c.get(f"/api/v1/projects/{pid}/items").json()
    items = items["items"] if isinstance(items, dict) else items
    body = None
    for it in items:
        r = c.get(f"/api/v1/items/{it['id']}/risk")
        if r.status_code == 200:
            body = r.json()
            break
    assert body is not None and "world_version" in body and isinstance(body["why_events"], list)


# ------------------------------------------------------------------ evidence ids
def test_sources_get_db_document_id(demo):
    _, pid = demo
    with sessionmaker(get_engine())() as db:
        doc = db.scalar(select(M.Document).where(M.Document.project_id == pid, M.Document.kind == "spec"))
        proj = db.get(M.Project, pid)
        from app.agents.base import Envelope, RunMeta
        env = Envelope(agent="A4_submittal", agent_version="1", run_id="r1", subject={"type": "item", "id": "x", "code": "x"},
                       status="ok", summary="s", result={}, confidence=1.0, confidence_band="high",
                       sources=[{"type": "document", "document_id": doc.sha256[:16], "page": 1}], run_meta=RunMeta())
        workflow.attach_db_document_ids(db, proj, env)
        assert env.sources[0]["db_document_id"] == doc.id


def test_suspicious_lines_carry_document_id_and_bbox(demo):
    _, pid = demo
    with sessionmaker(get_engine())() as db:
        docs = [d for d in db.scalars(select(M.Document).where(M.Document.project_id == pid)) if d.suspicious_content]
        assert docs, "demo bids contain a flagged line"
        x = docs[0].suspicious_content[0]
        assert x["document_id"] == docs[0].id and len(x["bbox"]) == 4


# ------------------------------------------------------------------ replay mode per request
def test_mode_override_is_task_local_and_never_touches_environ(monkeypatch):
    import os

    from app.llm import router
    before = dict(os.environ)
    base = router.mode()
    with router.mode_override("replay"):
        assert router.mode() == "replay"
    assert router.mode() == base and dict(os.environ) == before


# ------------------------------------------------------------------ MCP honesty
async def _call(tool, args):
    async with Client(__import__("app.mcp_server", fromlist=["mcp"]).mcp) as s:
        r = await s.call_tool(tool, args)
        return json.loads(r.content[0].text)


def test_create_bid_invites_needs_confirm_and_never_sends(demo):
    _, pid = demo
    args = {"project_id": pid, "package_code": "SWG-01", "deadline": "2027-01-01T10:00:00+00:00",
            "vendors": [{"name": "New Vendor", "email": "N@Example.com"}]}
    with sessionmaker(get_engine())() as db:
        n0 = db.query(M.Invite).count()
    out = anyio.run(_call, "create_bid_invites", args)
    assert out["created"] is False and out["sent"] is False and out["requires_confirmation"] is True
    with sessionmaker(get_engine())() as db:
        assert db.query(M.Invite).count() == n0
    out = anyio.run(_call, "create_bid_invites", {**args, "confirm": True})
    assert out["created"] is True and out["sent"] is False and len(out["invite_ids"]) == 1
    with sessionmaker(get_engine())() as db:
        inv = db.get(M.Invite, out["invite_ids"][0])
        assert inv.status == "created" and inv.sent_at is None and inv.email == "n@example.com"


# ------------------------------------------------------------------ xlsx bid sample
def test_xlsx_bid_sample_parses_and_extracts_total():
    from app.agents.a3_bid_leveling.extract import extract_bid
    from app.parsing.xlsx import parse_xlsx
    p = REPO_ROOT / "sample_docs" / "xlsx" / "bid_vendor_D_synthetic.xlsx"
    doc = parse_xlsx(p.read_bytes(), p.name)
    assert any("41500000" in ln.text for ln in doc.clean_lines())
    assert extract_bid(doc, 24).quoted_total == 41500000.0
