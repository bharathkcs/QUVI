"""Admin Overview dashboard call: shape, the nine plain agent names, alerts, and who may read it."""
import os

import pytest
from fastapi.testclient import TestClient

from app.main import app

TOKEN, VIEW = os.environ["ADMIN_URL_TOKEN"], os.environ["ADMIN_VIEW_TOKEN"]


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


def test_dashboard_has_every_panel(admin):
    r = admin.get("/api/v1/admin/dashboard?days=14")
    assert r.status_code == 200
    d = r.json()
    assert set(d) >= {"kpis", "series", "answers", "agents", "health", "alerts", "activity"}
    assert len(d["series"]["days"]) == 14 and len(d["series"]["runs"]) == 14 and len(d["series"]["cost_usd"]) == 14
    assert set(d["answers"]["outcomes"]) == {"verified", "partial", "abstained", "refused"}
    assert [a["name"] for a in d["agents"]] == ["Intake", "Vendor trust", "Bid leveling", "Submittal check", "Lead time",
                                                "Global watch", "Delivery risk", "Alternatives", "Ask"]
    assert {"database", "storage", "scheduler", "outbox", "llm"} <= set(d["health"])


def test_dashboard_flags_extractive_fallback_when_llm_off(admin):
    d = admin.get("/api/v1/admin/dashboard").json()
    assert d["health"]["llm"]["mode"] == "off"
    assert any("plain extraction" in a["title"] for a in d["alerts"])


def test_dashboard_days_is_bounded(admin):
    assert admin.get("/api/v1/admin/dashboard?days=2").status_code == 422
    assert admin.get("/api/v1/admin/dashboard?days=500").status_code == 422


def test_dashboard_needs_admin_and_view_token_can_read():
    with TestClient(app) as anon:
        assert anon.get("/api/v1/admin/dashboard").status_code in (401, 403, 404)
    with TestClient(app) as v:
        assert v.get(f"/console/{VIEW}").status_code == 200
        assert v.get("/api/v1/admin/dashboard").status_code == 200
