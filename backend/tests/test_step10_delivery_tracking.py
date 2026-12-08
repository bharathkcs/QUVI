"""Step 10 (TRACK03 gap plan): delivery tracking. A shipping notice email (tracking number, carrier, ship date, ETA, item
reference) or a manual *Update ETA* moves the item's expected arrival, is stamped on the item passport and re-runs
Delivery risk. A carrier tracking API is an interface behind a flag, off by default. Synthetic emails and items only."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.a1_intake.shipping import parse_shipping
from app.agents.a7_delivery_risk.agent import DeliveryRiskAgent, RiskInputs
from app.main import app

NOTICE = ("Your order has shipped", """Hello,
Your order for PO 4500012345, item TRF-77, has shipped.
Carrier: UPS
Tracking Number: 1Z999AA10123456784
Ship Date: 2027-03-02
Estimated Delivery: 2027-03-09
Thank you.""")


# ---------------------------------------------------------------- parser
def test_shipping_notice_is_read_with_every_field() -> None:
    n = parse_shipping(*NOTICE, item_codes=["TRF-77", "SWG-01"])
    assert n is not None
    assert n.carrier == "UPS" and n.tracking_number == "1Z999AA10123456784"
    assert n.ship_date == date(2027, 3, 2) and n.eta == date(2027, 3, 9)
    assert n.item_codes == ["TRF-77"] and "4500012345" in n.po_refs
    assert n.evidence["eta"] == "Estimated Delivery: 2027-03-09"


@pytest.mark.parametrize("subject, body", [
    ("Quotation for TRF-77", "Please find our price of $10,000. Delivery 12 weeks."),
    ("Meeting notes", "We discussed the shipping schedule for next month."),
])
def test_other_emails_are_not_shipping_notices(subject: str, body: str) -> None:
    assert parse_shipping(subject, body, item_codes=["TRF-77"]) is None


@pytest.mark.parametrize("line, eta", [
    ("ETA: 15 March 2027", date(2027, 3, 15)), ("Expected arrival: 03/16/2027", date(2027, 3, 16)),
    ("Estimated delivery date: Mar 17, 2027", date(2027, 3, 17)),
])
def test_eta_date_forms(line: str, eta: date) -> None:
    n = parse_shipping("Shipment dispatched", f"Item TRF-77 dispatched via FedEx. {line}", item_codes=["TRF-77"])
    assert n is not None and n.eta == eta and n.carrier == "FedEx"


def test_a_notice_without_an_item_reference_matches_nothing() -> None:
    n = parse_shipping("Your order has shipped", "Tracking Number: 1Z999AA10123456784. ETA: 2027-03-09", item_codes=["TRF-77"])
    assert n is not None and n.item_codes == []


# ---------------------------------------------------------------- Delivery risk with a carrier ETA
def _inp(eta: date | None, ros: date) -> RiskInputs:
    return RiskInputs(item_code="TRF-77", required_on_site=ros, total_float_days=0, lead_weeks={"p10": 20, "p50": 26, "p90": 34},
                      today=date(2027, 3, 3), shipped_eta=eta)


def test_carrier_eta_sets_the_arrival() -> None:
    early = DeliveryRiskAgent().run(_inp(date(2027, 3, 9), date(2027, 4, 1))).result
    late = DeliveryRiskAgent().run(_inp(date(2027, 4, 20), date(2027, 4, 1))).result
    assert date.fromisoformat(early["arrival"]["p50"]) <= date(2027, 3, 9) + timedelta(days=10)
    assert early["p_late"] < 0.05 and late["p_late"] > 0.95
    assert early["shipped"]["eta"] == "2027-03-09"


def test_without_an_eta_the_old_model_runs() -> None:
    r = DeliveryRiskAgent().run(_inp(None, date(2027, 4, 1))).result
    assert "shipped" not in r or r["shipped"] is None


def test_carrier_api_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.a7_delivery_risk.carriers import make_carrier
    monkeypatch.delenv("CARRIER_TRACKING", raising=False)
    assert make_carrier() is None


# ---------------------------------------------------------------- end to end on the sample project
@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Step10 Tester", "email": "step10@example.com"})
        yield client


@pytest.fixture(scope="module")
def item(c: TestClient) -> dict[str, Any]:
    demo = c.post("/api/v1/projects/demo").json()
    its = {i["code"]: i for i in c.get(f"/api/v1/projects/{demo['id']}/items").json()}
    return {"project": demo, **its["SWG-01"]}


def _risk(c: TestClient, item_id: str) -> dict[str, Any]:
    return dict(c.get(f"/api/v1/items/{item_id}").json()["risk"] or {})


def test_update_eta_moves_arrival_logs_and_reruns_risk(c: TestClient, item: dict[str, Any]) -> None:
    before = _risk(c, item["id"])
    ros = date.fromisoformat(str(item["required_on_site"]))
    eta = ros + timedelta(days=60)
    r = c.post(f"/api/v1/items/{item['id']}/eta", json={"eta": eta.isoformat(), "note": "Supplier phoned: ships late (synthetic)"})
    assert r.status_code == 200, r.text
    after = _risk(c, item["id"])
    assert after["run_id"] != before.get("run_id")
    assert after["result"]["shipped"]["eta"] == eta.isoformat() and after["result"]["p_late"] > 0.9
    events = c.get(f"/api/v1/items/{item['id']}/passport").json()
    assert any(e["event"] == "eta_updated" and eta.isoformat() in e["summary"] for e in events)


def test_update_eta_rejects_a_bad_date(c: TestClient, item: dict[str, Any]) -> None:
    assert c.post(f"/api/v1/items/{item['id']}/eta", json={"eta": "not-a-date"}).status_code == 422


def test_forwarded_carrier_email_moves_the_arrival(c: TestClient, item: dict[str, Any]) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.api.email_intake import process_email
    from app.db import get_engine
    from app.models import Item, Project
    ros = date.fromisoformat(str(item["required_on_site"]))
    eta = ros - timedelta(days=20)
    body = f"Item SWG-01 has shipped.\nCarrier: DHL\nTracking Number: 1234567890\nETA: {eta.isoformat()}"
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        p = db.get(Project, item["project"]["id"])
        assert p is not None
        out = process_email(db, p, {"provider": "imap", "provider_message_id": "ship-1@example.test", "sender": "noreply@carrier.example",
                                    "subject": "Shipment notification", "body": body}, [])
        assert out["status"] == "shipping" and out["item_code"] == "SWG-01"
        it = db.get(Item, item["id"])
        assert it is not None and it.shipped_eta == eta and (it.tracking or {}).get("carrier") == "DHL"
    risk = _risk(c, item["id"])
    assert risk["result"]["shipped"]["eta"] == eta.isoformat() and risk["result"]["p_late"] < 0.2
    events = c.get(f"/api/v1/items/{item['id']}/passport").json()
    assert any(e["event"] == "shipped" for e in events)
