"""W1 admin: the console is reached by a signed-in user whose email is in ADMIN_EMAILS (no secret URL, no extra login)."""
from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")
ADMIN, AUDITOR = "boss@example.com", "auditor@example.com"


@pytest.fixture
def as_user(login: Callable[..., object]) -> Iterator[Callable[[str], TestClient]]:
    opened: list[TestClient] = []

    def _open(email: str) -> TestClient:
        c = TestClient(app).__enter__()
        opened.append(c)
        login(c, email)
        return c
    yield _open
    for c in opened:
        c.__exit__(None, None, None)


def test_admin_email_gets_the_console_api(as_user: Callable[[str], TestClient]) -> None:
    who = as_user(ADMIN).get("/api/v1/admin/whoami")
    assert who.status_code == 200 and who.json() == {"read_only": False, "name": ADMIN}


def test_admin_email_gets_the_console_page(as_user: Callable[[str], TestClient]) -> None:
    from app.api.routes_admin import PREFIX
    r = as_user(ADMIN).get(f"/{PREFIX}")
    assert r.status_code == 200 and "<" in r.text


def test_ordinary_user_sees_not_found(as_user: Callable[[str], TestClient]) -> None:
    from app.api.routes_admin import PREFIX
    c = as_user(f"plain-{uuid.uuid4().hex[:8]}@example.com")
    assert c.get("/api/v1/admin/whoami").status_code == 404
    assert c.get(f"/{PREFIX}").status_code == 404


def test_view_only_admin_cannot_write(as_user: Callable[[str], TestClient]) -> None:
    c = as_user(AUDITOR)
    assert c.get("/api/v1/admin/whoami").json()["read_only"] is True
    target = c.get("/api/v1/me").json()["id"]
    assert c.post(f"/api/v1/admin/users/{target}/reset-password").status_code == 403


def test_secret_url_token_is_closed_when_auth_is_required() -> None:
    from app.api.routes_admin import PREFIX
    with TestClient(app) as c:
        assert c.get(f"/{PREFIX}/{os.environ['ADMIN_URL_TOKEN']}").status_code == 404
        assert c.get("/api/v1/admin/whoami").status_code == 404


def test_admin_reset_clears_password_and_signs_out(as_user: Callable[[str], TestClient],
                                                   login: Callable[..., object]) -> None:
    email = f"forgot-{uuid.uuid4().hex[:8]}@example.com"
    victim = as_user(email)
    uid = victim.get("/api/v1/me").json()["id"]
    r = as_user(ADMIN).post(f"/api/v1/admin/users/{uid}/reset-password")
    assert r.status_code == 200
    assert victim.get("/api/v1/me").status_code == 401
    with TestClient(app) as fresh:
        login(fresh, email, "brand new")                     # next login sets the new password
    audit = as_user(ADMIN).get("/api/v1/admin/audit").json()
    assert any(a["action"] == "user.reset_password" and a["target"] == email for a in audit)
