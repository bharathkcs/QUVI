"""W1 acceptance: simple email + password/PIN login, lockout, sessions, logout, change password, no secret leaks."""
from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.clock import get_clock
from app.db import get_engine
from app.main import app
from app.models import AuditLog, User

pytestmark = pytest.mark.usefixtures("auth_on")
LOGIN = "/api/v1/auth/login"


def _email() -> str:
    return f"w1-{uuid.uuid4().hex[:10]}@example.com"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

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


def _user(email: str) -> User:
    from sqlalchemy.orm import Session
    with Session(get_engine()) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        return u


def test_new_email_registers_and_is_signed_in(client: TestClient) -> None:
    email = _email()
    r = client.post(LOGIN, json={"email": email.upper(), "password": "1234"})
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == email and body["created"] is True
    assert client.get("/api/v1/me").json()["email"] == email
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


@pytest.mark.parametrize("password", ["1234", "correct horse"])
def test_pin_and_passphrase_both_work_on_return(client: TestClient, password: str) -> None:
    email = _email()
    assert client.post(LOGIN, json={"email": email, "password": password}).status_code == 200
    client.post("/api/v1/auth/logout")
    again = client.post(LOGIN, json={"email": email, "password": password})
    assert again.status_code == 200 and again.json()["created"] is False


def test_wrong_password_is_401(client: TestClient) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with TestClient(app) as other:
        r = other.post(LOGIN, json={"email": email, "password": "4321"})
        assert r.status_code == 401
        assert other.get("/api/v1/me").status_code == 401


def test_short_password_is_a_friendly_422(client: TestClient) -> None:
    r = client.post(LOGIN, json={"email": _email(), "password": "123"})
    assert r.status_code == 422
    assert "4" in r.json()["title"] and "character" in r.json()["title"].lower()


def test_bad_email_is_422(client: TestClient) -> None:
    assert client.post(LOGIN, json={"email": "nope", "password": "1234"}).status_code == 422


def test_five_wrong_tries_lock_with_retry_after_then_unlock(client: TestClient, clock: FakeClock) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with TestClient(app) as attacker:
        codes = [attacker.post(LOGIN, json={"email": email, "password": f"99{i:02d}"}).status_code for i in range(5)]
        assert codes == [401, 401, 401, 401, 429]
        locked = attacker.post(LOGIN, json={"email": email, "password": "1234"})     # even the right PIN waits
        assert locked.status_code == 429 and int(locked.headers["Retry-After"]) == 15 * 60
        clock.now += timedelta(minutes=15, seconds=1)
        assert attacker.post(LOGIN, json={"email": email, "password": "1234"}).status_code == 200


def test_per_ip_rate_limit_returns_429(client: TestClient, clock: FakeClock) -> None:
    from app.auth import limits
    codes = [client.post(LOGIN, json={"email": _email(), "password": "1234"}).status_code
             for _ in range(limits.LOGIN_PER_IP_PER_MINUTE + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}


def test_password_never_leaks_into_responses_logs_or_audit(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    secret = "zebra-pin-9137"
    email = _email()
    with caplog.at_level(logging.DEBUG):
        ok = client.post(LOGIN, json={"email": email, "password": secret})
        with TestClient(app) as other:
            bad = other.post(LOGIN, json={"email": email, "password": secret + "x"})
        me = client.get("/api/v1/me")
    assert bad.status_code == 401
    for text in (ok.text, bad.text, me.text, caplog.text):
        assert secret not in text and "password_hash" not in text
    assert any("login failed" in r.getMessage() for r in caplog.records)
    from sqlalchemy.orm import Session
    with Session(get_engine()) as db:
        assert not [a for a in db.scalars(select(AuditLog)) if secret in str(vars(a))]


def test_hash_stored_is_scrypt(client: TestClient) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    u = _user(email)
    assert u.password_hash and u.password_hash.startswith("scrypt$") and u.password_set_at is not None


def test_logout_clears_cookie(client: TestClient) -> None:
    client.post(LOGIN, json={"email": _email(), "password": "1234"})
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 200 and 'pd_uid=""' in r.headers["set-cookie"]
    assert client.get("/api/v1/me").status_code == 401


def test_change_password_invalidates_other_sessions(client: TestClient) -> None:
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with TestClient(app) as laptop:
        laptop.post(LOGIN, json={"email": email, "password": "1234"})
        assert laptop.get("/api/v1/me").status_code == 200
        wrong = client.post("/api/v1/auth/change-password", json={"old_password": "0000", "new_password": "5678"})
        assert wrong.status_code == 403
        r = client.post("/api/v1/auth/change-password", json={"old_password": "1234", "new_password": "new pass"})
        assert r.status_code == 200
        assert laptop.get("/api/v1/me").status_code == 401                    # session epoch bumped
    assert client.get("/api/v1/me").status_code == 200                       # this browser got a fresh cookie
    client.post("/api/v1/auth/logout")
    assert client.post(LOGIN, json={"email": email, "password": "1234"}).status_code == 401
    assert client.post(LOGIN, json={"email": email, "password": "new pass"}).status_code == 200


def test_change_password_enforces_minimum(client: TestClient) -> None:
    client.post(LOGIN, json={"email": _email(), "password": "1234"})
    r = client.post("/api/v1/auth/change-password", json={"old_password": "1234", "new_password": "12"})
    assert r.status_code == 422


def test_identify_is_closed_when_auth_is_required(client: TestClient) -> None:
    r = client.post("/api/v1/identify", json={"name": "Mallory", "email": _email()})
    assert r.status_code == 404


def test_dev_identify_cookie_is_refused_when_auth_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    with TestClient(app) as c:
        monkeypatch.setattr(get_settings(), "auth_required", False)
        assert c.post("/api/v1/identify", json={"name": "Dev User", "email": _email()}).status_code == 200
        monkeypatch.setattr(get_settings(), "auth_required", True)
        assert c.get("/api/v1/me").status_code == 401


def test_legacy_user_without_password_claims_it_on_first_login(client: TestClient) -> None:
    from sqlalchemy.orm import Session
    email = _email()
    with Session(get_engine()) as db:
        db.add(User(name="Old User", email=email))
        db.commit()
    assert client.post(LOGIN, json={"email": email, "password": "1234"}).status_code == 200
    assert _user(email).password_hash
    with TestClient(app) as other:
        assert other.post(LOGIN, json={"email": email, "password": "9999"}).status_code == 401


def test_blocked_user_cannot_log_in(client: TestClient) -> None:
    from sqlalchemy.orm import Session
    email = _email()
    client.post(LOGIN, json={"email": email, "password": "1234"})
    with Session(get_engine()) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        u.status = "blocked"
        db.commit()
    with TestClient(app) as c:
        assert c.post(LOGIN, json={"email": email, "password": "1234"}).status_code == 403


def test_me_reports_admin_flag(client: TestClient) -> None:
    assert client.post(LOGIN, json={"email": "boss@example.com", "password": "correct horse"}).json()["is_admin"] is True
    with TestClient(app) as other:
        assert other.post(LOGIN, json={"email": _email(), "password": "1234"}).json()["is_admin"] is False
