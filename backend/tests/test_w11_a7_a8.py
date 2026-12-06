"""W11: A8 gets the project network and specified product from the workflow; A7 ranking carries the latest safe PO date;
recovery what-ifs return before/after."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import models as M
from app.conductor import workflow
from app.db import get_engine
from app.main import app


@pytest.fixture
def demo():
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Asha W11", "email": "asha.w11@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects/demo").json()["id"]
        yield c, pid


def test_critical_path_ranking_carries_latest_safe_po_date(demo):
    c, pid = demo
    body = c.get(f"/api/v1/projects/{pid}/critical-path").json()
    assert body["ranking"] and all("latest_safe_po_date" in r and "po_overdue" in r for r in body["ranking"])
    assert any(r["latest_safe_po_date"] for r in body["ranking"])


def test_item_network_and_recovery_before_after(demo):
    _, pid = demo
    with sessionmaker(get_engine())() as db:
        p = db.get(M.Project, pid)
        it = db.scalar(select(M.Item).where(M.Item.project_id == pid, M.Item.code == "SWG-01"))
        nw = workflow.item_network(db, p, it)
        assert nw and nw["item"] == "SWG-01" and nw["current_lead_weeks"] > 0
        opts = workflow.recovery_whatifs(db, p, it, alternative_weeks={"p10": 5, "p50": 6, "p90": 8})
    actions = {o["action"] for o in opts}
    assert {"expedite_fabrication", "alternative"} <= actions
    assert all({"finish_p80_before", "finish_p80_after", "project_days_saved_p80"} <= set(o) for o in opts)


def test_recovery_endpoint(demo):
    c, pid = demo
    iid = c.get(f"/api/v1/projects/{pid}/items").json()
    iid = (iid["items"] if isinstance(iid, dict) else iid)[0]["id"]
    r = c.post(f"/api/v1/items/{iid}/risk/recovery", json={})
    assert r.status_code == 200 and "options" in r.json()


def test_specified_product_parses_lines():
    class L:
        def __init__(self, t): self.text = t
    class D:
        def clean_lines(self): return [L("Part number: MX-17"), L("Manufacturer: Contoso Power")]
    assert workflow.specified_product(D()) == {"part_number": "MX-17", "manufacturer": "Contoso Power"}
    class E:
        def clean_lines(self): return [L("Manufacturer: X")]
    assert workflow.specified_product(E()) is None
