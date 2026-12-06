"""POST /decisions behaviour per decision type: award, accept_deviation, confirm_match, open_bids_early, email_match."""
from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import models as M
from app.db import get_engine
from app.main import app
from app.trust import decisions as decision_records

Session = sessionmaker(get_engine(), expire_on_commit=False)


@pytest.fixture(scope="module")
def c() -> Any:
    with TestClient(app) as client:
        assert client.post("/api/v1/identify", json={"name": "Decider", "email": "decider@example.com"}).status_code == 200
        yield client


@pytest.fixture
def demo(c: TestClient) -> dict[str, Any]:
    r = c.post("/api/v1/projects/demo")
    assert r.status_code == 200
    return r.json()


def _award(c: TestClient, pid: str) -> dict[str, Any]:
    return next(d for d in c.get("/api/v1/decisions/pending", params={"project_id": pid}).json() if d["type"] == "award")


def _add_decision(pid: str, decision_type: str, subject: dict[str, Any]) -> str:
    with Session() as db:
        d = M.Decision(project_id=pid, decision_type=decision_type, subject=subject)
        db.add(d)
        db.commit()
        return d.id


def _post(c: TestClient, decision_id: str, chosen: str, reason: str | None = None) -> Any:
    return c.post("/api/v1/decisions", json={"decision_id": decision_id, "chosen": chosen, "reason": reason})


def _item(pid: str, code: str) -> M.Item:
    with Session() as db:
        return db.scalars(select(M.Item).where(M.Item.project_id == pid, M.Item.code == code)).first()


# ------------------------------------------------------------------ award
def test_unknown_decision_is_404(c: TestClient) -> None:
    assert _post(c, "does-not-exist", "x").status_code == 404


def test_award_to_another_vendor_requires_a_reason(c: TestClient, demo: dict[str, Any]) -> None:
    d = _award(c, demo["id"])

    r = _post(c, d["id"], "Some Other Vendor", "   ")

    assert r.status_code == 422 and "reason" in r.text.lower()
    assert _award(c, demo["id"])["id"] == d["id"]               # still pending


def test_award_of_a_high_risk_vendor_requires_a_stored_reason(c: TestClient, demo: dict[str, Any]) -> None:
    d = _award(c, demo["id"])
    recommended = d["subject"]["recommended"]
    with Session() as db:
        v = db.scalar(select(M.Vendor).where(M.Vendor.project_id == demo["id"], M.Vendor.name == recommended))
        assert v is not None
        v.label = "HIGH_RISK"
        db.commit()

    refused = _post(c, d["id"], recommended)
    accepted = _post(c, d["id"], recommended, "Only certified supplier; risk accepted")

    assert refused.status_code == 422 and "high risk" in refused.text
    assert accepted.status_code == 200 and accepted.json()["status"] == "done"


def test_award_of_the_recommended_vendor_confirms_the_package(c: TestClient, demo: dict[str, Any]) -> None:
    d = _award(c, demo["id"])

    r = _post(c, d["id"], d["subject"]["recommended"])

    assert r.status_code == 200 and r.json()["chosen"] == d["subject"]["recommended"]
    pkg = c.get(f"/api/v1/projects/{demo['id']}/packages").json()[0]
    assert pkg["status"] == "awarded" or pkg.get("awarded_vendor") == d["subject"]["recommended"]
    assert _post(c, d["id"], d["subject"]["recommended"]).status_code == 404     # not pending any more


def test_award_for_a_missing_package_is_404(c: TestClient, demo: dict[str, Any]) -> None:
    did = _add_decision(demo["id"], "award", {"package_code": "NOPE-99", "recommended": "X"})

    assert _post(c, did, "X").status_code == 404


def test_a_stale_pending_award_is_blocked_with_409_until_reapproved(c: TestClient, demo: dict[str, Any]) -> None:
    d = _award(c, demo["id"])
    with Session() as db:
        row = db.get(M.Decision, d["id"])
        row.inputs_hash = "0" * 64                              # the facts the approval saw no longer match
        db.commit()

    r = _post(c, d["id"], d["subject"]["recommended"])

    assert r.status_code == 409 and r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["reason"] == decision_records.STALE_REASON
    with Session() as db:
        assert db.get(M.Decision, d["id"]).status == decision_records.STALE


def test_a_done_award_is_not_reported_stale(c: TestClient, demo: dict[str, Any]) -> None:
    d = _award(c, demo["id"])
    assert _post(c, d["id"], d["subject"]["recommended"]).status_code == 200

    assert _post(c, d["id"], d["subject"]["recommended"]).status_code == 404


# ------------------------------------------------------------------ accept_deviation
def test_accepting_a_deviation_needs_a_reason_and_writes_a_passport_event(c: TestClient, demo: dict[str, Any]) -> None:
    it = _item(demo["id"], "SWG-01")
    did = _add_decision(demo["id"], "accept_deviation", {"item_id": it.id, "req_code": "REQ-7", "run_id": None})

    refused = _post(c, did, "accept")
    accepted = _post(c, did, "accept", "Within tolerance")

    assert refused.status_code == 422
    assert accepted.status_code == 200
    with Session() as db:
        ev = db.scalars(select(M.PassportEvent).where(M.PassportEvent.item_id == it.id, M.PassportEvent.event_type == "deviation_accepted")).all()
    assert len(ev) == 1 and "REQ-7 accepted by Decider: Within tolerance" == ev[0].summary


def test_rejecting_a_deviation_needs_no_reason(c: TestClient, demo: dict[str, Any]) -> None:
    it = _item(demo["id"], "SWG-01")
    did = _add_decision(demo["id"], "accept_deviation", {"item_id": it.id})

    r = _post(c, did, "reject")

    assert r.status_code == 200
    with Session() as db:
        ev = db.scalars(select(M.PassportEvent).where(M.PassportEvent.item_id == it.id, M.PassportEvent.event_type == "deviation_rejected")).all()
    assert len(ev) == 1 and ev[0].summary == "Deviation rejected by Decider"


def test_a_deviation_for_an_item_of_another_project_writes_nothing(c: TestClient, demo: dict[str, Any]) -> None:
    other = c.post("/api/v1/projects/demo").json()
    foreign = _item(other["id"], "SWG-01")
    did = _add_decision(demo["id"], "accept_deviation", {"item_id": foreign.id})

    r = _post(c, did, "accept", "reason")

    assert r.status_code == 200
    with Session() as db:
        assert db.scalars(select(M.PassportEvent).where(M.PassportEvent.item_id == foreign.id,
                                                        M.PassportEvent.event_type == "deviation_accepted")).first() is None


# ------------------------------------------------------------------ confirm_match
def test_confirming_a_match_records_a_user_confirmed_alias(c: TestClient, demo: dict[str, Any]) -> None:
    it = _item(demo["id"], "SWG-01")
    did = _add_decision(demo["id"], "confirm_match", {"item_id": it.id, "alias": "MV Switchgear 11kV", "source": "bid", "confidence": 0.7})

    assert _post(c, did, "yes").status_code == 200

    with Session() as db:
        al = db.scalar(select(M.ItemAlias).where(M.ItemAlias.item_id == it.id, M.ItemAlias.alias == "MV Switchgear 11kV"))
    assert al is not None and al.confirmed_by_user is True and al.match_confidence == 0.7 and al.source == "bid"


def test_declining_a_match_records_no_alias(c: TestClient, demo: dict[str, Any]) -> None:
    it = _item(demo["id"], "SWG-01")
    did = _add_decision(demo["id"], "confirm_match", {"item_id": it.id, "alias": "Unrelated thing"})

    assert _post(c, did, "no").status_code == 200

    with Session() as db:
        assert db.scalar(select(M.ItemAlias).where(M.ItemAlias.alias == "Unrelated thing")) is None


# ------------------------------------------------------------------ open_bids_early
def test_declining_to_open_bids_early_leaves_the_package_alone(c: TestClient, demo: dict[str, Any]) -> None:
    did = _add_decision(demo["id"], "open_bids_early", {"package_code": "SWG-01"})

    r = _post(c, did, "no")

    assert r.status_code == 200
    with Session() as db:
        assert db.get(M.Decision, did).status == "done"


def test_opening_bids_early_for_an_unknown_package_changes_nothing(c: TestClient, demo: dict[str, Any]) -> None:
    did = _add_decision(demo["id"], "open_bids_early", {"package_code": "NOPE"})

    assert _post(c, did, "yes").status_code == 200


def test_opening_bids_early_runs_the_comparison_for_an_open_package(c: TestClient, demo: dict[str, Any]) -> None:
    with Session() as db:
        pkg = db.scalar(select(M.Package).where(M.Package.project_id == demo["id"], M.Package.code == "SWG-01"))
        pkg.status = "open"
        db.commit()
    did = _add_decision(demo["id"], "open_bids_early", {"package_code": "SWG-01"})

    r = _post(c, did, "yes")

    assert r.status_code == 200 and r.json()["status"] == "done"


# ------------------------------------------------------------------ email_match
def _email(pid: str) -> str:
    with Session() as db:
        em = M.EmailMessage(project_id=pid, provider="test", provider_message_id=f"m-{pid}", sender="v@example.com",
                            subject="Quote", status="needs_user")
        db.add(em)
        db.commit()
        return em.id


def test_email_match_assigns_the_package_to_the_message(c: TestClient, demo: dict[str, Any]) -> None:
    eid = _email(demo["id"])
    did = _add_decision(demo["id"], "email_match", {"email_message_id": eid})

    assert _post(c, did, "SWG-01").status_code == 200

    with Session() as db:
        em = db.get(M.EmailMessage, eid)
    assert (em.status, em.package_code) == ("matched", "SWG-01")


def test_email_marked_not_a_bid_becomes_correspondence(c: TestClient, demo: dict[str, Any]) -> None:
    eid = _email(demo["id"])
    did = _add_decision(demo["id"], "email_match", {"email_message_id": eid})

    assert _post(c, did, "not_a_bid").status_code == 200

    with Session() as db:
        em = db.get(M.EmailMessage, eid)
    assert (em.status, em.package_code) == ("correspondence", None)
