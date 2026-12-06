"""HANDOFF 2.B: "Try the sample project" copies a prebuilt template; "Run live" is a background job; one bootstrap call."""
from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import get_engine
from app.main import app
from app.models import ProjectMember


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    mp = pytest.MonkeyPatch()
    mp.setenv("DEMO_TEMPLATE", "on")
    mp.setenv("DEMO_PREWARM", "off")
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Template Owner", "email": "tmpl-owner@example.com"})
        yield c
    mp.undo()


@pytest.fixture(scope="module")
def copies(client: TestClient) -> list[dict[str, Any]]:
    out = []
    for _ in range(2):
        r = client.post("/api/v1/demo/load?mode=recorded")
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def _ids(client: TestClient, project_id: str) -> set[str]:
    found: set[str] = set()
    for pkg in client.get(f"/api/v1/projects/{project_id}/packages").json():
        found.add(pkg["id"])
        r = client.get(f"/api/v1/packages/{pkg['id']}/items")
        if r.status_code == 200:
            found.update(i["id"] for i in r.json())
    return found


def test_copies_come_from_the_template(copies: list[dict[str, Any]]) -> None:
    assert all(c.get("prepared") is True for c in copies)
    assert copies[0]["project_id"] != copies[1]["project_id"]


def test_two_copies_share_no_ids(client: TestClient, copies: list[dict[str, Any]]) -> None:
    a, b = (_ids(client, c["project_id"]) for c in copies)
    assert a and b and not (a & b)


def test_owner_is_a_member_of_each_copy(client: TestClient, copies: list[dict[str, Any]]) -> None:
    mine = {p["id"] for p in client.get("/api/v1/projects").json()}
    assert {c["project_id"] for c in copies} <= mine
    with sessionmaker(get_engine())() as db:
        for c in copies:
            members = db.scalars(select(ProjectMember).where(ProjectMember.project_id == c["project_id"])).all()
            assert [m.role for m in members] == ["owner"]


def test_passport_chain_still_verifies(client: TestClient, copies: list[dict[str, Any]]) -> None:
    v = client.get("/api/v1/audit/verify").json()
    assert v["ok"] is True and v["checked"] > 0


def test_answer_endpoint_works_on_a_copy(client: TestClient, copies: list[dict[str, Any]]) -> None:
    pkgs = client.get(f"/api/v1/projects/{copies[1]['project_id']}/packages").json()
    pkg = next(p for p in pkgs if p["code"] == "SWG-01")
    r = client.get(f"/api/v1/packages/{pkg['id']}/answer")
    assert r.status_code == 200 and r.json()["package_code"] == "SWG-01"


def test_live_background_job_reports_progress_and_is_private(client: TestClient) -> None:
    r = client.post("/api/v1/demo/load?mode=live&background=true")
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    deadline = time.monotonic() + 120
    seen: dict[str, Any] = {}
    while time.monotonic() < deadline:
        seen = client.get(f"/api/v1/demo/jobs/{job_id}").json()
        assert 0 <= seen["progress"] <= 1
        if seen["status"] != "running":
            break
        time.sleep(0.3)
    assert seen["status"] == "done" and seen["project_id"] and seen["progress"] == 1.0
    other = TestClient(app)
    other.post("/api/v1/identify", json={"name": "Someone Else", "email": "tmpl-other@example.com"})
    assert other.get(f"/api/v1/demo/jobs/{job_id}").status_code == 404
    assert client.get("/api/v1/demo/jobs/" + "0" * 32).status_code == 404


def test_bootstrap_signed_out_shape() -> None:
    r = TestClient(app).get("/api/v1/bootstrap?lang=en")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"runtime_config", "session", "i18n", "projects", "announcements"}
    assert body["projects"] == []
    assert not body["session"].get("user")
    assert r.headers["cache-control"] == "no-store"


def test_bootstrap_signed_in_lists_projects(client: TestClient, copies: list[dict[str, Any]]) -> None:
    body = client.get("/api/v1/bootstrap?lang=ta").json()
    assert {c["project_id"] for c in copies} <= {p["id"] for p in body["projects"]}
