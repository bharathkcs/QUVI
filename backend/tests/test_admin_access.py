"""Admins added in the admin console: they get the console at once; server-setting admins and yourself cannot be removed;
only an existing account can be made an admin. Synthetic emails only."""
import os

import pytest
from fastapi.testclient import TestClient

from app.auth import roles
from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]


@pytest.fixture()
def console():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


def _person(email: str) -> TestClient:
    c = TestClient(app)
    c.post("/api/v1/identify", json={"name": "New Admin", "email": email})
    return c


def test_added_admin_gets_the_console_and_can_be_removed(console):
    person = _person("new.admin@example.com")
    assert person.get("/admin/").status_code == 404
    assert console.post("/api/v1/admin/admins", json={"email": "New.Admin@example.com", "level": "full"}).status_code == 200
    assert roles.is_admin("new.admin@example.com")
    assert person.get("/admin/").status_code == 200
    rows = {r["email"]: r for r in console.get("/api/v1/admin/admins").json()}
    assert rows["new.admin@example.com"]["source"] == "console" and rows["new.admin@example.com"]["has_account"]
    assert rows["boss@example.com"]["source"] == "server"
    assert console.delete("/api/v1/admin/admins/new.admin@example.com").status_code == 200
    assert not roles.is_admin("new.admin@example.com") and person.get("/admin/").status_code == 404


def test_view_only_level_and_moving_between_levels(console):
    _person("viewer.admin@example.com")
    console.post("/api/v1/admin/admins", json={"email": "viewer.admin@example.com", "level": "view"})
    assert roles.is_admin_viewer("viewer.admin@example.com") and not roles.is_admin("viewer.admin@example.com")
    console.post("/api/v1/admin/admins", json={"email": "viewer.admin@example.com", "level": "full"})
    assert roles.is_admin("viewer.admin@example.com") and not roles.is_admin_viewer("viewer.admin@example.com")


def test_guards(console):
    r = console.post("/api/v1/admin/admins", json={"email": "nobody.yet@example.com"})
    assert r.status_code == 422 and "sign up first" in r.json()["detail"]
    assert console.post("/api/v1/admin/admins", json={"email": "boss@example.com"}).status_code == 409
    assert console.delete("/api/v1/admin/admins/boss@example.com").status_code == 409
    assert console.delete("/api/v1/admin/admins/never@example.com").status_code == 404


def test_an_admin_cannot_remove_themselves():
    boss = _person("boss@example.com")
    _person("helper@example.com")
    assert boss.post("/api/v1/admin/admins", json={"email": "helper@example.com"}).status_code == 200
    helper = TestClient(app)
    helper.post("/api/v1/identify", json={"name": "Helper", "email": "helper@example.com"})
    assert helper.delete("/api/v1/admin/admins/helper@example.com").status_code == 409


def test_view_only_admin_cannot_add_admins():
    with TestClient(app) as viewer:
        viewer.post("/api/v1/identify", json={"name": "Auditor", "email": "auditor@example.com"})
        _person("someone@example.com")
        assert viewer.post("/api/v1/admin/admins", json={"email": "someone@example.com"}).status_code == 403
