"""W11 review fixes: scoped A8 baseline, sanitised source errors, debarment replace/delete, MCP invite validation,
reminder hardening, typed alternative_weeks."""
import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import models as M
from app.config import get_settings
from app.db import get_engine
from app.main import app
from tests import test_w11_gaps as _gaps

_call = _gaps._call
demo = _gaps.demo  # shared pytest fixture, re-exported so tests here can request it


def _doc(*texts):
    return SimpleNamespace(clean_lines=lambda: [SimpleNamespace(text=t) for t in texts])


def test_specified_product_none_when_spec_has_several_parts():
    from app.conductor.workflow import specified_product
    assert specified_product(_doc("Part number: A-1", "Manufacturer: X"))["part_number"] == "A-1"
    assert specified_product(_doc("Part number: A-1", "Part number: B-2")) is None
    assert specified_product(_doc("Part number: A-1", "Part number: a-1"))["part_number"] == "A-1"


def test_source_error_is_sanitised():
    from app.conductor.workflow import safe_error
    out = safe_error(RuntimeError("GET https://feed.example.com/x?api_key=SECRET123 failed"))
    assert "SECRET123" not in out and "feed.example.com" not in out and out.startswith("RuntimeError")


def test_debarment_extra_columns_422_replace_and_delete(tmp_path, monkeypatch, demo):
    c, _ = demo
    monkeypatch.setenv("DEBARMENT_LISTS_DIR", str(tmp_path))
    email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    c.post("/api/v1/identify", json={"name": "Admin", "email": email})
    monkeypatch.setattr(get_settings(), "admin_emails", email)
    r = c.post("/api/v1/debarment/import", files={"file": ("l.csv", b"name,source,date\nA,S,2026-01-01,extra\n", "text/csv")})
    assert r.status_code == 422 and "Line 2" in r.text
    up = lambda n, q="": c.post(
        f"/api/v1/debarment/import{q}", files={"file": ("l.csv", f"name,source,date\n{n},S,2026-01-01\n".encode(), "text/csv")}
    )
    assert up("One").json()["entries"] == 1
    assert up("Two").json()["entries"] == 2
    r = up("Three", "?replace=true").json()
    assert r["entries"] == 1 and len(list(tmp_path.glob("imported_*.csv"))) == 1
    assert c.delete("/api/v1/debarment/import/bad.csv").status_code in (404, 422)
    assert c.delete(f"/api/v1/debarment/import/{r['file']}").json()["status"] == "NOT_CHECKED"
    monkeypatch.setattr(get_settings(), "admin_emails", "")
    assert c.delete("/api/v1/debarment/import/imported_x.csv").status_code == 403


def test_mcp_preview_validates_package_and_payload(demo):
    _, pid = demo
    base = {"project_id": pid, "deadline": "2027-01-01T10:00:00+00:00", "vendors": [{"name": "V", "email": "v@example.com"}]}
    for bad in (
        {**base, "package_code": "NOPE-99"},
        {**base, "package_code": "SWG-01", "vendors": ["str"]},
        {**base, "package_code": "SWG-01", "deadline": "2020-01-01T00:00:00+00:00"},
        {**base, "package_code": "SWG-01", "deadline": "garbage"},
        {**base, "package_code": "SWG-01", "vendors": [{"name": f"v{i}", "email": f"v{i}@e.com"} for i in range(60)]},
    ):
        with pytest.raises(ExceptionGroup):  # anyio wraps the MCP client error in a task-group ExceptionGroup
            anyio.run(_call, "create_bid_invites", bad)


def test_reminders_sanitise_and_skip_ancient():
    from app.conductor.reminders import queue_certificate_reminders

    with sessionmaker(get_engine())() as db, TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Owner R", "email": f"o-{uuid.uuid4().hex[:6]}@example.com"})
        pid = c.post("/api/v1/projects", json={"name": "Rem"}).json()["id"]
        v = M.Vendor(project_id=pid, name="Evil\r\nBcc: x@y.com")
        db.add(v)
        db.flush()
        today = date(2026, 12, 5)
        db.add_all(
            [
                M.Certificate(vendor_id=v.id, kind="iso", number="N1", valid_to=today + timedelta(days=5)),
                M.Certificate(vendor_id=v.id, kind="bis", valid_to=today - timedelta(days=2000)),
            ]
        )
        db.commit()
        assert queue_certificate_reminders(db, today) == 1
        msgs = db.scalars(select(M.OutboxMessage).where(M.OutboxMessage.idempotency_key.like("email:certificate_expiry:certificate:%"))).all()
        subj = [m.payload_json["subject"] for m in msgs if "Evil" in m.payload_json["subject"]]
        assert subj and all("\r" not in s and "\n" not in s for s in subj)
        db.commit()


def test_recovery_alternative_weeks_validated(demo):
    c, pid = demo
    item = c.get(f"/api/v1/projects/{pid}/items").json()
    item = item[0] if isinstance(item, list) else item["items"][0]
    for bad in (
        {"p10": "x", "p50": 1, "p90": 2},
        {"p10": -1, "p50": 1, "p90": 2},
        {"p10": 1, "p50": 1, "p90": 99999},
        {"p10": 1, "p50": 2, "p90": 3, "z": 1},
    ):
        assert c.post(f"/api/v1/items/{item['id']}/risk/recovery", json={"alternative_weeks": bad}).status_code == 422
