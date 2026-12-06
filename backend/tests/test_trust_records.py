"""X-01 stored evidence, X-03 decision records + STALE approvals, X-06 hash-chained audit log (API level)."""
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app import models as M
from app.db import get_engine
from app.main import app
from app.trust import audit_chain

Session = sessionmaker(get_engine(), expire_on_commit=False)


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        assert client.post("/api/v1/identify", json={"name": "Trust Tester", "email": "trust.tester@example.com"}).status_code == 200
        yield client


@pytest.fixture(scope="module")
def demo(c):
    r = c.post("/api/v1/projects/demo")
    assert r.status_code == 200
    return r.json()


def _award(c, pid):
    return next(d for d in c.get("/api/v1/decisions/pending", params={"project_id": pid}).json() if d["type"] == "award")


def _bid_pdf(path, total="INR 3,85,00,000"):
    cv = canvas.Canvas(str(path))
    cv.setFont("Helvetica", 11)
    cv.drawString(72, 750, "Corrected offer (synthetic)")
    cv.drawString(72, 730, f"Grand total: {total}")
    cv.save()
    return path.read_bytes()


# ------------------------------------------------------------------ X-01
def test_evidence_rows_stored_and_served(c, demo):
    with Session() as db:
        a3 = db.scalar(select(M.AgentRun).where(M.AgentRun.project_id == demo["id"], M.AgentRun.agent.like("A3%")))
        srcs = [s for s in a3.envelope["sources"] if s.get("type") == "document"]
        assert srcs and all(s.get("evidence_id") for s in srcs)
        row = db.get(M.EvidenceRow, srcs[0]["evidence_id"])
        assert row is not None and row.run_id == a3.id and row.page == srcs[0]["page"] and row.quote == srcs[0]["quote"]
    r = c.get(f"/api/v1/evidence/{srcs[0]['evidence_id']}")
    assert r.status_code == 200
    body = r.json()
    assert body["verify_status"] == srcs[0]["verify_status"] and body["quote"] == srcs[0]["quote"]
    assert body["verify_status_now"] in ("VERIFIED", "QUOTE_NOT_FOUND", "VALUE_NOT_IN_QUOTE", "LOW_OCR", "PAGE_MISSING")
    assert c.get("/api/v1/evidence/does-not-exist").status_code == 404


def test_evidence_of_another_user_is_hidden(demo):
    with Session() as db:
        a3 = db.scalar(select(M.AgentRun).where(M.AgentRun.project_id == demo["id"], M.AgentRun.agent.like("A3%")))
        eid = next(s["evidence_id"] for s in a3.envelope["sources"] if s.get("evidence_id"))
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Other", "email": "other.trust@example.com"})
        assert other.get(f"/api/v1/evidence/{eid}").status_code == 404


# ------------------------------------------------------------------ X-03
def test_recommendation_carries_a_decision_record(c, demo):
    d = _award(c, demo["id"])
    rec = c.get(f"/api/v1/decisions/{d['id']}").json()
    assert rec["status"] == "pending" and rec["stale"] is False and len(rec["inputs_hash"]) == 64
    assert rec["records"][0]["decided_by"] == "rules" and rec["rules_version"] and rec["model_version"]


def test_corrected_bid_makes_approval_stale_and_award_409(c, tmp_path):
    p = c.post("/api/v1/projects/demo").json()
    d = _award(c, p["id"])
    r = c.post(f"/api/v1/decisions/{d['id']}/approve", json={"role": "project_manager"})
    assert r.status_code == 200 and r.json()["records"][-1]["decided_by"] == "human:project_manager"
    pkg = c.get(f"/api/v1/projects/{p['id']}/packages").json()[0]
    up = c.post(f"/api/v1/packages/{pkg['id']}/bids/upload", data={"vendor_name": d["subject"]["recommended"]},
                files={"file": ("corrected.pdf", _bid_pdf(tmp_path / "corrected.pdf"), "application/pdf")})
    assert up.status_code == 200
    rec = c.get(f"/api/v1/decisions/{d['id']}").json()
    assert rec["status"] == "STALE" and rec["stale"] is True and rec["current_inputs_hash"] != rec["inputs_hash"]
    r = c.post("/api/v1/decisions", json={"decision_id": d["id"], "chosen": d["subject"]["recommended"]})
    assert r.status_code == 409 and r.json()["reason"] == "inputs_changed"
    # re-approving on the new facts unblocks the award
    assert c.post(f"/api/v1/decisions/{d['id']}/approve", json={"role": "project_manager"}).json()["status"] == "pending"
    r = c.post("/api/v1/decisions", json={"decision_id": d["id"], "chosen": d["subject"]["recommended"]})
    assert r.status_code == 200 and r.json()["status"] == "done"
    rec = c.get(f"/api/v1/decisions/{d['id']}").json()
    assert rec["records"][-1]["decided_by"].startswith("human:")


def test_canonical_hash_is_order_independent():
    from app.trust.decisions import inputs_hash
    assert inputs_hash({"a": 1, "b": [1, 2]}) == inputs_hash({"b": [1, 2], "a": 1})
    assert inputs_hash({"a": 1}) != inputs_hash({"a": 2})


# ------------------------------------------------------------------ X-06
def test_passport_events_are_chained_and_verify_ok(c, demo):
    with Session() as db:
        rows = list(db.scalars(select(M.PassportEvent).where(M.PassportEvent.project_id == demo["id"])))
        assert rows and all(r.hash and len(r.hash) == 64 for r in rows)
    r = c.get("/api/v1/audit/verify")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["checked"] >= len(rows)


def test_edited_row_is_reported(c, demo):
    with Session() as db:
        ev = db.scalars(select(M.PassportEvent).where(M.PassportEvent.project_id == demo["id"])
                        .order_by(M.PassportEvent.created_at)).all()[1]
        db.execute(text("UPDATE passport_events SET summary = 'tampered' WHERE id = :i"), {"i": ev.id})
        db.commit()
        try:
            r = c.get("/api/v1/audit/verify").json()
            assert r["ok"] is False and r["broken_id"] == ev.id
        finally:
            db.execute(text("UPDATE passport_events SET summary = :s WHERE id = :i"), {"s": ev.summary, "i": ev.id})
            db.commit()
    assert c.get("/api/v1/audit/verify").json()["ok"] is True


def test_money_action_fails_when_its_event_cannot_be_written(monkeypatch):
    with Session() as db:
        proj = db.scalars(select(M.Project)).first()

        def boom(*a, **k):
            raise RuntimeError("disk full")
        monkeypatch.setattr(audit_chain, "_chain_new_events", boom)
        with pytest.raises(audit_chain.MoneyGateError):
            audit_chain.write_money_event(db, proj.id, None, "award_requested", "test")
        db.rollback()


def test_chain_hash_formula():
    ev = M.PassportEvent(id="x1", project_id="p", agent="US", event_type="t", summary="s", status="ok", confidence=1.0)
    import hashlib
    from datetime import datetime
    ev.created_at = datetime(2026, 12, 5, 10, 0, 0)
    want = hashlib.sha256(("prev" + audit_chain.canonical_event(ev)).encode()).hexdigest()
    assert audit_chain.event_hash("prev", ev) == want
