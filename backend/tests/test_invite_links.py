"""Copy a supplier's bid link at any time (owner report 2026-12-08): POST /invites/{id}/link issues a fresh private link
for a supplier who has not bid yet. The old link stops working (only a hash is stored, so the old one cannot be shown).
Only the package owner can do it; a supplier who already bid keeps their link."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Link Tester", "email": "links@example.com"})
        yield client


@pytest.fixture(scope="module")
def invite(c: TestClient) -> dict[str, Any]:
    p = c.post("/api/v1/projects", json={"name": "Links project", "site_city": "Chennai"}).json()
    pk = c.post(f"/api/v1/projects/{p['id']}/packages", json={"code": "GEN-L1", "title": "Generator"}).json()
    deadline = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    out = c.post(f"/api/v1/packages/{pk['id']}/invites",
                 json={"deadline": deadline, "vendors": [{"name": "Vendor L (synthetic)", "email": "l@vendor-l.example"}]}).json()
    return {"package": pk, "invite": out[0]}


def test_create_returns_a_link_per_supplier(invite: dict[str, Any]) -> None:
    assert "/b/" in invite["invite"]["link"]


def test_new_link_works_and_the_old_one_stops(c: TestClient, invite: dict[str, Any]) -> None:
    old = invite["invite"]["link"].split("/b/")[1]
    r = c.post(f"/api/v1/invites/{invite['invite']['id']}/link")
    assert r.status_code == 200
    new = r.json()["link"].split("/b/")[1]
    assert new != old
    assert c.get(f"/api/v1/portal/{new}").status_code == 200
    assert c.get(f"/api/v1/portal/{old}").status_code == 404


def test_another_user_cannot_get_the_link(invite: dict[str, Any]) -> None:
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Someone Else", "email": "other-links@example.com"})
        assert other.post(f"/api/v1/invites/{invite['invite']['id']}/link").status_code in (403, 404)


def test_unknown_invite_is_404(c: TestClient) -> None:
    assert c.post("/api/v1/invites/nope/link").status_code == 404
