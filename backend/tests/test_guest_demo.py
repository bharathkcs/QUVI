"""Guest demo ("Try the sample project, no sign-up"): a read-only viewer session on one shared sample project."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.auth import guest
from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")


def _start(client: TestClient) -> dict:
    r = client.post("/api/v1/auth/guest")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def visitor() -> Iterator[tuple[TestClient, dict]]:
    with TestClient(app) as c:
        yield c, _start(c)


def test_guest_lands_in_the_shared_sample_project(visitor: tuple[TestClient, dict]) -> None:
    c, me = visitor
    assert me["guest"] is True and me["is_admin"] is False
    assert c.get(f"/api/v1/projects/{me['project_id']}").status_code == 200
    assert me["project_id"] in {p["id"] for p in c.get("/api/v1/projects").json()}
    assert c.get("/api/v1/auth/session").json()["user"]["guest"] is True


def test_every_guest_shares_one_project() -> None:
    with TestClient(app) as a, TestClient(app) as b:
        first, second = _start(a), _start(b)
    assert first["project_id"] == second["project_id"] and first["id"] != second["id"]


def test_guest_cannot_change_anything(visitor: tuple[TestClient, dict]) -> None:
    c, me = visitor
    pid = me["project_id"]
    attempts = [
        c.post("/api/v1/projects", json={"name": "Mine"}),
        c.post("/api/v1/projects/demo"),
        c.post("/api/v1/demo/load?mode=recorded"),
        c.patch("/api/v1/me", json={"language": "hi"}),
        c.post(f"/api/v1/projects/{pid}/members", json={"email": "x@example.com", "role": "approver"}),
        c.post("/api/v1/demo/upload", data={"project_id": pid, "kind": "bid"}, files={"file": ("b.pdf", b"%PDF-1.4", "application/pdf")}),
    ]
    for r in attempts:
        assert r.status_code == 403, (r.request.url, r.text)
        assert "read-only demo" in r.text


def test_guest_cannot_send_questions_or_what_ifs(visitor: tuple[TestClient, dict]) -> None:
    c, me = visitor
    r = c.post("/api/v1/ask", json={"project_id": me["project_id"], "question": "Which vendor is recommended?"})
    assert r.status_code == 403 and "read-only demo" in r.text


def test_guest_session_ends_after_a_day(visitor: tuple[TestClient, dict]) -> None:
    c, me = visitor
    from app.db import get_engine
    from app.models import User
    from sqlalchemy.orm import Session

    with Session(get_engine()) as db:
        db.get(User, me["id"]).created_at = datetime.now(timezone.utc) - timedelta(hours=guest.SESSION_HOURS + 1)
        db.commit()
    r = c.get(f"/api/v1/projects/{me['project_id']}")
    assert r.status_code == 401 and "demo session has ended" in r.text


def test_reserved_guest_addresses_cannot_sign_in() -> None:
    with TestClient(app) as c:
        for email in (guest.HOST_EMAIL, f"guest-abc@{guest.GUEST_DOMAIN}"):
            r = c.post("/api/v1/auth/login", json={"email": email, "password": "Quvi@2026x"})
            assert r.status_code == 403, r.text


def test_guest_starts_are_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guest, "STARTS_PER_IP_PER_HOUR", 1)
    with TestClient(app) as c:
        _start(c)
        assert c.post("/api/v1/auth/guest").status_code == 429
