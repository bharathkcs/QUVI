"""Sign in vs create account (explicit modes) and forgot password with an emailed 6-digit code."""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.auth import reset_code
from app.auth.clock import get_clock
from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")
LOGIN = "/api/v1/auth/login"
FORGOT = "/api/v1/auth/forgot-password"
RESET = "/api/v1/auth/reset-password"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Iterator[FakeClock]:
    fake = FakeClock()
    app.dependency_overrides[get_clock] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _email() -> str:
    return f"reset-{uuid.uuid4().hex[:10]}@example.com"


def _sent_code(client: TestClient, email: str) -> str:
    """Asks for a code and returns the one that was emailed."""
    with patch("app.api.routes_auth.send_email") as send:
        r = client.post(FORGOT, json={"email": email})
    assert r.status_code == 200
    assert send.call_count == 1
    body = send.call_args.args[2]
    return "".join(ch for ch in body.split("Your code is ")[1][:7] if ch.isdigit())


def test_signin_mode_refuses_an_unknown_email(client: TestClient, clock: FakeClock) -> None:
    r = client.post(LOGIN, json={"email": _email(), "password": "1234", "mode": "signin"})
    assert r.status_code == 404
    assert "Create account" in r.json()["detail"]


def test_signup_mode_creates_then_refuses_a_second_signup(client: TestClient, clock: FakeClock) -> None:
    email = _email()
    r = client.post(LOGIN, json={"email": email, "password": "1234", "name": "Asha", "mode": "signup"})
    assert r.status_code == 200 and r.json()["created"] is True and r.json()["name"] == "Asha"
    again = client.post(LOGIN, json={"email": email, "password": "5678", "mode": "signup"})
    assert again.status_code == 409
    ok = client.post(LOGIN, json={"email": email, "password": "1234", "mode": "signin"})
    assert ok.status_code == 200 and ok.json()["created"] is False


def test_forgot_password_does_not_reveal_unknown_emails(client: TestClient, clock: FakeClock) -> None:
    with patch("app.api.routes_auth.send_email") as send:
        r = client.post(FORGOT, json={"email": _email()})
    assert r.status_code == 200 and r.json()["ok"] is True
    send.assert_not_called()


def test_reset_with_the_emailed_code_sets_the_new_password(client: TestClient, clock: FakeClock) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234", "mode": "signup"})
    client.post("/api/v1/auth/logout")
    code = _sent_code(client, email)
    assert len(code) == reset_code.CODE_DIGITS
    r = client.post(RESET, json={"email": email, "code": code, "new_password": "9876"})
    assert r.status_code == 200 and r.json()["email"] == email
    assert client.get("/api/v1/auth/session").json()["signed_in"] is True
    assert client.post(LOGIN, json={"email": email, "password": "1234", "mode": "signin"}).status_code != 200
    assert client.post(LOGIN, json={"email": email, "password": "9876", "mode": "signin"}).status_code == 200
    reused = client.post(RESET, json={"email": email, "code": code, "new_password": "5555"})
    assert reused.status_code == 400, "a code stops working once the password has changed"


def test_wrong_and_expired_codes_are_refused(client: TestClient, clock: FakeClock) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234", "mode": "signup"})
    code = _sent_code(client, email)
    wrong = "000000" if code != "000000" else "111111"
    assert client.post(RESET, json={"email": email, "code": wrong, "new_password": "9876"}).status_code == 400
    clock.now += timedelta(minutes=25)
    assert client.post(RESET, json={"email": email, "code": code, "new_password": "9876"}).status_code == 400


def test_code_checker_accepts_the_previous_window_only() -> None:
    now = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    code = reset_code.make_code("a@example.com", "hash", now)
    assert reset_code.code_ok("a@example.com", "hash", code, now + timedelta(minutes=9))
    assert not reset_code.code_ok("a@example.com", "other-hash", code, now)
    assert not reset_code.code_ok("a@example.com", "hash", code, now + timedelta(minutes=21))
    assert not reset_code.code_ok("a@example.com", "hash", "12", now)
