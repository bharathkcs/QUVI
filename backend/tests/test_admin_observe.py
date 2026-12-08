"""Console Visitors, AI questions and System status: shape, live API checks, and who may read them."""
import os

import pytest
from fastapi.testclient import TestClient

from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


def test_visitors_has_places_devices_and_funnel(admin):
    admin.post("/api/v1/t", json={"events": [{"name": "landing_view", "path": "/"}, {"name": "cta_signup", "path": "/"}]})
    r = admin.get("/api/v1/admin/visitors?days=30")
    assert r.status_code == 200
    d = r.json()
    assert set(d) >= {"totals", "funnel", "series", "cities", "states", "countries", "devices", "os", "browsers", "recent"}
    assert [f["step"] for f in d["funnel"]] == ["Visited the site", "Clicked sign up or the sample", "Created an account",
                                                "Used the app", "Asked the AI"]
    assert len(d["series"]["days"]) == 30 and len(d["series"]["sessions"]) == 30
    assert {"sessions", "visitors", "live_now", "new_accounts"} <= set(d["totals"])


def test_visitors_days_is_bounded(admin):
    assert admin.get("/api/v1/admin/visitors?days=0").status_code == 422
    assert admin.get("/api/v1/admin/visitors?days=999").status_code == 422


def test_ai_questions_is_paged_with_outcome_summary(admin):
    d = admin.get("/api/v1/admin/ai/questions?page=1&page_size=5").json()
    assert {"total", "page", "page_size", "items", "summary"} <= set(d)
    assert set(d["summary"]["outcomes"]) == {"verified", "partial", "abstained", "refused"}
    assert d["page_size"] == 5


def test_system_status_checks_every_api_live(admin):
    d = admin.get("/api/v1/admin/system/status").json()
    assert d["overall"] in {"operational", "degraded", "down"}
    names = {p["name"] for p in d["apis"]}
    assert {"Liveness", "Readiness (database + storage)", "Runtime settings"} <= names
    live = next(p for p in d["apis"] if p["path"] == "/healthz")
    assert live["state"] in {"up", "slow"} and live["code"] == 200
    assert {s["name"] for s in d["services"]} >= {"Database", "File storage", "AI provider", "Background jobs"}
    assert {"live_now", "active_30m"} <= set(d["sessions"])
    assert {"per_5min", "groups", "requests_hour"} <= set(d["traffic"]) and len(d["traffic"]["per_5min"]) == 12


def test_status_checks_are_not_logged_as_usage(admin):
    before = admin.get("/api/v1/admin/system/status").json()["traffic"]["requests_day"]
    after = admin.get("/api/v1/admin/system/status").json()["traffic"]["requests_day"]
    assert after - before <= 2      # only the admin's own status calls, never the internal checks
    assert all(p["state"] != "down" for p in admin.get("/api/v1/admin/system/status").json()["apis"])


def test_new_pages_need_admin():
    with TestClient(app) as anon:
        for p in ("/api/v1/admin/visitors", "/api/v1/admin/ai/questions", "/api/v1/admin/system/status"):
            assert anon.get(p).status_code in (401, 403, 404)
