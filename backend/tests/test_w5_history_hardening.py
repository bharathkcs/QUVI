"""W5 review fixes: vendor-shift uncertainty keeps coverage, delivered-PO history is per project, idempotent and bounded,
imports are audited, the history endpoints are rate limited."""
import uuid
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.a5_lead_time import delivery_history as dh
from app.agents.a5_lead_time.agent import LeadTimeAgent
from app.agents.a5_lead_time.history import vendor_slip_shift, widen_for_shift
from app.config import get_settings
from app.db import get_engine
from app.main import app
from app.ml.lead_time_conformal import COVERAGE_BAND, DATA_PATH, quarter_key, time_split
from app.models import AuditLog, Item, VendorDeliveryHistory
from app.security import limits

PSEUDO_VENDORS_PER_CATEGORY = 6


# ------------------------------------------------------------------ vendor-shift uncertainty
def test_shift_uncertainty_widens_tails_and_keeps_p50():
    weeks = {"p10": 8.0, "p50": 10.0, "p90": 13.0}
    assert widen_for_shift(weeks, 0.0) == weeks
    wide = widen_for_shift(weeks, 0.1)
    assert wide["p50"] == 10.0 and wide["p10"] < 8.0 and wide["p90"] > 13.0
    noisy = vendor_slip_shift([{"quoted_weeks": 10, "actual_weeks": a} for a in (8, 14, 9, 15, 12)], 0.0, "V")
    calm = vendor_slip_shift([{"quoted_weeks": 10, "actual_weeks": a} for a in (12, 12.1, 11.9, 12, 12)], 0.0, "V")
    assert noisy["shift_se"] > calm["shift_se"] > 0


def _qdate(q: str) -> date:
    y, n = quarter_key(q)
    return date(y, 3 * (n - 1) + 1, 1)


@pytest.mark.parametrize("last_n", [None, 5])
def test_dev_coverage_stays_in_band_with_time_ordered_vendor_history(last_n):
    """Dev data only (no blind rows): pseudo-vendors inside each category, history = their orders from earlier quarters
    (all of them, or only the last 5: the small-history case where the shift is noisiest)."""
    df = pd.read_csv(DATA_PATH)
    df["vk"] = df.category + "|" + (df.order_id.str[-2:].astype(int) % PSEUDO_VENDORS_PER_CATEGORY).astype(str)
    df["qk"] = df.order_quarter.map(quarter_key)
    _, _, te = time_split(df)
    hit = 0
    for _, r in te.iterrows():
        prev = df[(df.vk == r.vk) & (df.qk < r.qk)]
        hist = [{"quoted_weeks": a, "actual_weeks": b} for a, b in zip(prev.vendor_quoted_weeks, prev.actual_lead_time_weeks, strict=True)]
        hist = hist[-last_n:] if last_n else hist
        w = LeadTimeAgent().run(r.order_id, r.category, r.rating_class, float(r.vendor_quoted_weeks), r.manufacturer_region,
                                _qdate(r.order_quarter), today=date(2026, 12, 4), vendor=r.vk, vendor_history=hist).result
        hit += w["weeks"]["p10"] <= r.actual_lead_time_weeks <= w["weeks"]["p90"]
    cov = hit / len(te)
    assert COVERAGE_BAND[0] <= cov <= COVERAGE_BAND[1], cov


# ------------------------------------------------------------------ delivered-PO history
@pytest.fixture
def demo_item():
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "W5 H", "email": f"w5h-{uuid.uuid4().hex[:6]}@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects/demo").json()["id"]
        it = next(i for i in c.get(f"/api/v1/projects/{pid}/items").json() if i["vendor"] and i["quoted_lead_time_weeks"])
        vendor = f"Tenant Vendor {uuid.uuid4().hex[:6]}"
        with Session(get_engine()) as db:
            row = db.get(Item, it["id"])
            row.po_date, row.vendor_name = date(2025, 1, 6), vendor
            db.commit()
        yield c, pid, it["id"], vendor


def _deliver(c, item_id: str, on: date):
    return c.post(f"/api/v1/items/{item_id}/delivered", json={"delivered_on": on.isoformat()})


def test_delivered_is_idempotent_per_item(demo_item):
    c, pid, item_id, vendor = demo_item
    for weeks in (20, 22, 22):
        assert _deliver(c, item_id, date(2025, 1, 6) + timedelta(weeks=weeks)).status_code == 200
    with Session(get_engine()) as db:
        hist = dh.history_for(db, vendor, project_id=pid)
    assert len(hist) == 1 and hist[0]["actual_weeks"] == 22.0


def test_delivered_rejects_future_and_implausible_dates(demo_item):
    c, _, item_id, _ = demo_item
    assert _deliver(c, item_id, date.today() + timedelta(days=1)).status_code == 422
    with Session(get_engine()) as db:
        row = db.get(Item, item_id)
        row.po_date = date(2010, 1, 1)
        db.commit()
    r = _deliver(c, item_id, date.today())
    assert r.status_code == 422 and "weeks" in r.text


def test_delivered_rows_do_not_reach_other_projects(demo_item):
    c, pid, item_id, vendor = demo_item
    assert _deliver(c, item_id, date(2025, 6, 2)).status_code == 200
    with Session(get_engine()) as db:
        db.add(VendorDeliveryHistory(vendor_key=dh.vendor_key(vendor), vendor_name=vendor, quoted_weeks=10, actual_weeks=11,
                                     source="csv_import"))
        db.commit()
        own = dh.history_for(db, vendor, project_id=pid)
        other = dh.history_for(db, vendor, project_id="another-project")
        unscoped = dh.history_for(db, vendor)
    assert {h["source"] for h in own} == {"delivered_po", "csv_import"}
    assert [h["source"] for h in other] == ["csv_import"] and [h["source"] for h in unscoped] == ["csv_import"]


def test_import_writes_an_audit_entry(monkeypatch):
    with TestClient(app) as c:
        email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
        c.post("/api/v1/identify", json={"name": "Admin H", "email": email})
        monkeypatch.setattr(get_settings(), "admin_emails", email)
        body = f"vendor,quoted_weeks,actual_weeks\nAudit Co {uuid.uuid4().hex[:6]},10,12\n".encode()
        assert c.post("/api/v1/vendors/delivery-history/import", files={"file": ("h.csv", body, "text/csv")}).status_code == 200
    with Session(get_engine()) as db:
        entries = list(db.scalars(select(AuditLog).where(AuditLog.actor == email)))
    assert [e.action for e in entries] == ["delivery_history.import"] and entries[0].after["imported"] == 1


def test_history_endpoints_are_rate_limited():
    rule = next(r for r in limits.API_RULES if r.name == "delivery_history")
    assert rule.matches("POST", "/api/v1/items/abc/delivered")
    assert rule.matches("POST", "/api/v1/vendors/delivery-history/import")
    assert not rule.matches("GET", "/api/v1/items/abc/delivered")
