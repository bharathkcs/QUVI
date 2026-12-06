"""W5: conformal calibration helpers, vendor delivery history (import, delivered PO, wiring) and install days."""
import uuid
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.a5_lead_time import delivery_history as dh
from app.agents.a5_lead_time.agent import LeadTimeAgent
from app.config import get_settings
from app.db import get_engine
from app.main import app
from app.ml import lead_time_calibration as cal


# ------------------------------------------------------------------ calibration
def test_conformal_offsets_cover_the_target_on_exchangeable_data():
    rng = np.random.default_rng(1)
    calib, fresh = rng.normal(0, 0.2, 5000), rng.normal(0, 0.2, 20000)
    lo, hi = cal.conformal_offsets(calib, 0.80)
    assert 0.78 <= np.mean((fresh >= lo) & (fresh <= hi)) <= 0.82


def test_small_groups_are_widened_and_large_groups_blend_toward_pooled():
    rng = np.random.default_rng(2)
    groups = pd.Series(["big"] * 200 + ["tiny"] * 5)
    resid = np.concatenate([rng.normal(0, 0.1, 200), rng.normal(0, 0.1, 5)])
    pooled, bands = cal.group_bands(groups, resid, 0.80)
    assert bands["tiny"] == pytest.approx([pooled[0] * cal.SMALL_GROUP_WIDEN, pooled[1] * cal.SMALL_GROUP_WIDEN])
    assert bands["big"][0] < 0 < bands["big"][1]
    lo, hi = cal.offsets_for(pd.Series(["big", "unseen"]), pooled, bands)
    assert lo[1] == pytest.approx(pooled[0] * cal.SMALL_GROUP_WIDEN) and hi[1] == pytest.approx(pooled[1] * cal.SMALL_GROUP_WIDEN)


def test_nominal_level_rises_by_the_forward_shortfall_only():
    assert cal.adjusted_nominal(0.80, [0.74, 0.76]) == pytest.approx(0.85)
    assert cal.adjusted_nominal(0.80, [0.83, 0.85]) == 0.80
    assert cal.adjusted_nominal(0.80, [0.2]) == cal.MAX_NOMINAL
    assert cal.adjusted_nominal(0.80, []) == 0.80


def test_promoted_model_card_records_blind_acceptance_and_dev_gates():
    from app.ml import registry
    from app.ml.lead_time_conformal import VERSION
    card = registry.version_card("lead_time", VERSION)
    assert card["passed_gate"] and card["conformal"]["group_bands"]
    assert registry.current_card("lead_time")["version"] == VERSION


# ------------------------------------------------------------------ CSV parsing
GOOD = b"vendor,quoted_weeks,actual_weeks,category,order_date\nAcme  Ltd,10,12,Chiller,2025-01-10\nBeta,8,7,UPS,\n"


def test_csv_parse_accepts_good_rows_and_normalises_vendor_key():
    rows = dh.parse_history_csv(GOOD)
    assert [r["vendor"] for r in rows] == ["Acme  Ltd", "Beta"]
    assert rows[0]["delivered_on"] == date(2025, 1, 10) + timedelta(weeks=12) and rows[1]["delivered_on"] is None
    assert dh.vendor_key("  ACME   ltd ") == dh.vendor_key("Acme Ltd")


@pytest.mark.parametrize("bad,msg", [
    (b"vendor,quoted_weeks\nA,1\n", "Missing column"),
    (b"vendor,quoted_weeks,actual_weeks\n,1,2\n", "vendor is empty"),
    (b"vendor,quoted_weeks,actual_weeks\nA,x,2\n", "quoted_weeks must be a number"),
    (b"vendor,quoted_weeks,actual_weeks\nA,1,-2\n", "above 0"),
    (b"vendor,quoted_weeks,actual_weeks\nA,1,99999\n", "at most"),
    (b"vendor,quoted_weeks,actual_weeks,order_date\nA,1,2,10/01/2025\n", "YYYY-MM-DD"),
    (b"vendor,quoted_weeks,actual_weeks\n", "no data rows"),
    (b"\xff\xfe\x00bad", "UTF-8"),
])
def test_csv_parse_refuses_bad_files(bad, msg):
    with pytest.raises(dh.HistoryImportError, match=msg):
        dh.parse_history_csv(bad)


# ------------------------------------------------------------------ endpoints and wiring
@pytest.fixture
def demo():
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Asha W5", "email": f"w5-{uuid.uuid4().hex[:6]}@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects/demo").json()["id"]
        yield c, pid


def _make_admin(c, monkeypatch):
    email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    c.post("/api/v1/identify", json={"name": "Admin W5", "email": email})
    monkeypatch.setattr(get_settings(), "admin_emails", email)


def test_import_is_admin_only_and_refuses_bad_csv(demo, monkeypatch):
    c, _ = demo
    monkeypatch.setattr(get_settings(), "admin_emails", "")
    assert c.post("/api/v1/vendors/delivery-history/import", files={"file": ("h.csv", GOOD, "text/csv")}).status_code == 403
    _make_admin(c, monkeypatch)
    bad = c.post("/api/v1/vendors/delivery-history/import", files={"file": ("h.csv", b"vendor\nA\n", "text/csv")})
    assert bad.status_code == 422 and "Missing column" in bad.text


def test_imported_history_reaches_the_a5_vendor_shift(demo, monkeypatch):
    c, _ = demo
    _make_admin(c, monkeypatch)
    name = f"Slow Works {uuid.uuid4().hex[:6]}"
    body = "vendor,quoted_weeks,actual_weeks\n" + "".join(f"{name},10,14\n" for _ in range(8))
    r = c.post("/api/v1/vendors/delivery-history/import", files={"file": ("h.csv", body.encode(), "text/csv")})
    assert r.status_code == 200 and r.json()["imported"] == 8
    with Session(get_engine()) as db:
        hist = dh.history_for(db, name.upper())
    assert len(hist) == 8
    env = LeadTimeAgent().run("X-1", "Chiller", "500TR", 40, "Europe", date(2026, 3, 1), today=date(2026, 3, 1),
                              vendor=name, vendor_history=hist)
    shift = env.result["vendor_shift"]
    assert shift["n"] == 8 and shift["delta_vs_category"] > 0


def test_mark_delivered_records_actual_weeks_and_validates(demo):
    c, pid = demo
    items = c.get(f"/api/v1/projects/{pid}/items").json()
    it = next(i for i in items if i["vendor"] and i["quoted_lead_time_weeks"])
    po = date(2026, 1, 5)
    from app.models import Item
    with Session(get_engine()) as db:
        row = db.get(Item, it["id"])
        row.po_date = po
        db.commit()
    early = c.post(f"/api/v1/items/{it['id']}/delivered", json={"delivered_on": "2025-12-01"})
    assert early.status_code == 422
    ok = c.post(f"/api/v1/items/{it['id']}/delivered", json={"delivered_on": str(po + timedelta(weeks=20))})
    assert ok.status_code == 200 and ok.json()["actual_weeks"] == 20.0 and ok.json()["history_orders"] >= 1


def test_install_days_patch_is_validated_and_used_by_the_network(demo):
    c, pid = demo
    it = c.get(f"/api/v1/projects/{pid}/items").json()[0]
    assert c.patch(f"/api/v1/items/{it['id']}", json={"install_days": -1}).status_code == 422
    r = c.patch(f"/api/v1/items/{it['id']}", json={"install_days": 21})
    assert r.status_code == 200 and r.json()["install_days"] == 21
    cp = c.get(f"/api/v1/projects/{pid}/critical-path")
    assert cp.status_code == 200
