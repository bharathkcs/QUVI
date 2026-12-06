"""User-created alerts and what-if scenarios (routes_scenarios): create, list, scope, validation, delete."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def user() -> Iterator[TestClient]:
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Scenario User", "email": "scenario.user@example.com"}).status_code == 200
        yield c


@pytest.fixture(scope="module")
def project(user: TestClient) -> dict[str, str]:
    r = user.post("/api/v1/projects/demo")
    assert r.status_code == 200
    return r.json()


def _body(**kw: object) -> dict[str, object]:
    return {"title": "Port strike at Chennai", "description": "Dock workers on strike", "location": "Chennai Port",
            "category": "strike", "severity": 8, "extra_days": 12, "affected_items": ["CH-03"], "notes": "Heard from agent"} | kw


def test_create_lists_with_alerts_and_estimates_impact(user: TestClient, project: dict[str, str]) -> None:
    r = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body())
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["origin"] == "custom" and out["severity"] == 8 and out["affected_items"] == ["CH-03"]
    assert "Port strike at Chennai" in out["message"] and "12 days" in out["message"]
    sc = out["scenario"]
    assert sc["created_by"] == "Scenario User" and sc["impact"][0]["code"] == "CH-03"
    imp = sc["impact"][0]
    if imp["estimated"]:
        assert imp["arrival_p50_after"] > (imp["arrival_p50_now"] or "")
        if imp.get("p_late_after") is not None and imp["p_late_now"] is not None:
            assert imp["p_late_after"] >= imp["p_late_now"]
    all_alerts = user.get("/api/v1/alerts", params={"project_id": project["id"]}).json()
    assert any(a["id"] == out["id"] for a in all_alerts)
    custom = user.get(f"/api/v1/projects/{project['id']}/alerts/custom").json()
    assert [a["id"] for a in custom][:1] == [out["id"]] and custom[0]["scenario"]["notes"] == "Heard from agent"


def test_what_if_kind_is_labelled(user: TestClient, project: dict[str, str]) -> None:
    r = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body(kind="what_if", affected_items=[], extra_days=0))
    assert r.status_code == 201 and r.json()["message"].startswith("What-if:")


@pytest.mark.parametrize("bad", [{"severity": 0}, {"severity": 11}, {"title": "x"}, {"extra_days": -1}, {"extra_days": 400},
                                 {"category": "aliens"}, {"unexpected": 1}, {"affected_items": [""]}])
def test_validation(user: TestClient, project: dict[str, str], bad: dict[str, object]) -> None:
    assert user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body(**bad)).status_code == 422


def test_unknown_item_rejected(user: TestClient, project: dict[str, str]) -> None:
    r = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body(affected_items=["NOPE-99"]))
    assert r.status_code == 422 and "NOPE-99" in r.text


def test_other_user_cannot_see_create_or_delete(user: TestClient, project: dict[str, str]) -> None:
    mine = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body()).json()
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Other", "email": "scenario.other@example.com"})
        assert other.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body()).status_code == 404
        assert other.get(f"/api/v1/projects/{project['id']}/alerts/custom").status_code == 404
        assert other.delete(f"/api/v1/alerts/{mine['id']}/custom").status_code == 404


def test_delete_only_custom(user: TestClient, project: dict[str, str]) -> None:
    mine = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body()).json()
    assert user.delete(f"/api/v1/alerts/{mine['id']}/custom").status_code == 204
    alerts = user.get("/api/v1/alerts", params={"project_id": project["id"]}).json()
    assert mine["id"] not in [a["id"] for a in alerts]
    feed = next((a for a in alerts if not a["message"].startswith(("Reported by your team", "What-if"))), None)
    if feed:
        assert user.delete(f"/api/v1/alerts/{feed['id']}/custom").status_code == 404


def test_custom_alert_can_be_handled_like_any_alert(user: TestClient, project: dict[str, str]) -> None:
    mine = user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body(severity=3)).json()
    assert user.post(f"/api/v1/alerts/{mine['id']}/ack").json()["status"] == "handled"


def test_custom_scenario_does_not_touch_shared_world_events(user: TestClient, project: dict[str, str]) -> None:
    before = len(user.get("/api/v1/watch/events", params={"project_id": project["id"]}).json())
    user.post(f"/api/v1/projects/{project['id']}/alerts/custom", json=_body(location="Strait of Hormuz", affected_items=["TX-02"]))
    assert len(user.get("/api/v1/watch/events", params={"project_id": project["id"]}).json()) == before
