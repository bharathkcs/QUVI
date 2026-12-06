"""W1 review fixes: admin-email claim guard, blocked-state probing, logout revocation, proxy IP hop."""
from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics import client_ip
from app.config import get_settings
from app.db import get_engine
from app.main import app
from app.models import User

pytestmark = pytest.mark.usefixtures("auth_on")
LOGIN = "/api/v1/auth/login"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _email() -> str:
    return f"rf-{uuid.uuid4().hex[:10]}@example.com"


def test_admin_email_cannot_be_self_claimed_when_closed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "admin_self_claim", False)
    monkeypatch.setattr(get_settings(), "admin_emails", f"{_email()},new-admin@example.com")
    r = client.post(LOGIN, json={"email": "new-admin@example.com", "password": "attacker"})
    assert r.status_code == 403
    with Session(get_engine()) as db:
        assert db.scalar(select(User).where(User.email == "new-admin@example.com")) is None


def test_admin_account_without_password_cannot_be_claimed_when_closed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with Session(get_engine()) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        u.password_hash = None
        db.commit()
    monkeypatch.setattr(get_settings(), "admin_self_claim", False)
    monkeypatch.setattr(get_settings(), "admin_emails", email)
    with TestClient(app) as c:
        assert c.post(LOGIN, json={"email": email, "password": "attacker"}).status_code == 403


def test_blocked_state_is_not_revealed_without_the_password(client: TestClient) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with Session(get_engine()) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        u.status = "blocked"
        db.commit()
    with TestClient(app) as c:
        assert c.post(LOGIN, json={"email": email, "password": "0000"}).status_code == 401
        assert c.post(LOGIN, json={"email": email, "password": "1234"}).status_code == 403


def test_logout_revokes_a_copied_cookie(client: TestClient) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    stolen = client.cookies.get("pd_uid")
    assert stolen
    client.post("/api/v1/auth/logout")
    with TestClient(app) as thief:
        thief.cookies.set("pd_uid", stolen)
        assert thief.get("/api/v1/me").status_code == 401


def test_client_ip_uses_the_trusted_hop_not_the_first_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.requests import Request
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    scope = {"type": "http", "headers": [(b"x-forwarded-for", b"6.6.6.6, 203.0.113.9")], "client": ("10.0.0.1", 1)}
    assert client_ip(Request(scope)) == "203.0.113.9"
