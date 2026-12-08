"""Console lists paged in the database: 10 by default, page and size honoured, bounded, searchable, admin only."""
import os

import pytest
from fastapi.testclient import TestClient

from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]
LISTS = ["/pages/audit", "/pages/access-log", "/pages/users", "/pages/projects", "/pages/people", "/pages/failed-jobs", "/pages/visits"]


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


@pytest.mark.parametrize("path", LISTS)
def test_every_list_is_paged_ten_by_default(admin, path):
    d = admin.get(f"/api/v1/admin{path}").json()
    assert {"total", "page", "page_size", "items"} <= set(d)
    assert d["page"] == 1 and d["page_size"] == 10 and len(d["items"]) <= 10


@pytest.mark.parametrize("path", LISTS)
def test_page_size_is_bounded(admin, path):
    d = admin.get(f"/api/v1/admin{path}?page=0&page_size=100000").json()
    assert d["page"] == 1 and d["page_size"] == 200


def test_pages_do_not_overlap(admin):
    for _i in range(3):     # make sure there is more than one page of audit rows
        admin.put("/api/v1/admin/config/features.analytics", json={"value": True})
    p1 = admin.get("/api/v1/admin/pages/audit?page=1&page_size=1").json()
    p2 = admin.get("/api/v1/admin/pages/audit?page=2&page_size=1").json()
    assert p1["total"] >= 2 and p1["items"][0]["id"] != p2["items"][0]["id"]


def test_users_page_has_totals_and_search(admin):
    d = admin.get("/api/v1/admin/pages/users?q=zz-no-such-person").json()
    assert d["total"] == 0 and d["items"] == []
    assert {"all", "active", "blocked", "new_7d"} <= set(d["totals"])


def test_lists_need_admin():
    with TestClient(app) as anon:
        for p in LISTS:
            assert anon.get(f"/api/v1/admin{p}").status_code in (401, 403, 404)
