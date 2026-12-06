"""GET /auth/session: the UI's first call. It never answers 401, so the login screen starts with no failed request."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")
SESSION = "/api/v1/auth/session"


def test_anonymous_caller_gets_signed_out_state_not_401() -> None:
    with TestClient(app) as c:
        r = c.get(SESSION)
    assert r.status_code == 200
    assert r.json() == {"signed_in": False, "user": None}


def test_signed_in_caller_gets_own_profile_only() -> None:
    email = f"sess-{uuid.uuid4().hex[:10]}@example.com"
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": email, "password": "1234"}).status_code == 200
        body = c.get(SESSION).json()
        me = c.get("/api/v1/me").json()
    assert body["signed_in"] is True
    assert body["user"] == me
    assert "password_hash" not in body["user"]


def test_session_ends_after_logout() -> None:
    email = f"sess-{uuid.uuid4().hex[:10]}@example.com"
    with TestClient(app) as c:
        c.post("/api/v1/auth/login", json={"email": email, "password": "1234"})
        c.post("/api/v1/auth/logout")
        assert c.get(SESSION).json() == {"signed_in": False, "user": None}
