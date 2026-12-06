"""W1 CSRF: state-changing API requests from another origin are refused (Origin / Referer / Sec-Fetch-Site check)."""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.auth import csrf
from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")


@pytest.fixture
def signed_in(login: Callable[..., object]) -> Iterator[TestClient]:
    with TestClient(app) as c:
        login(c, f"csrf-{uuid.uuid4().hex[:8]}@example.com")
        yield c


def test_cross_origin_post_is_blocked(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Evil project"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["type"] == "csrf_rejected"


def test_cross_site_fetch_metadata_is_blocked(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Evil project"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_same_site_fetch_without_trusted_origin_is_blocked(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Evil"}, headers={"Sec-Fetch-Site": "same-site"})
    assert r.status_code == 403
    r = signed_in.post("/api/v1/projects", json={"name": "Evil"},
                       headers={"Sec-Fetch-Site": "same-site", "Origin": "https://evil.example.test"})
    assert r.status_code == 403


def test_same_site_fetch_with_trusted_origin_passes(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Good"},
                       headers={"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:3000"})
    assert r.status_code == 200


def test_cross_origin_referer_is_blocked_when_origin_is_missing(signed_in: TestClient) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Evil"}, headers={"Referer": "https://evil.example/page"})
    assert r.status_code == 403


def test_cross_origin_login_is_blocked() -> None:
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", json={"email": "victim@example.com", "password": "1234"},
                   headers={"Origin": "https://evil.example"})
        assert r.status_code == 403


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://testserver"}, {"Origin": "http://localhost:3000"},
                                     {"Sec-Fetch-Site": "same-origin"}, {"Referer": "http://testserver/projects/"}])
def test_same_origin_and_non_browser_posts_pass(signed_in: TestClient, headers: dict[str, str]) -> None:
    r = signed_in.post("/api/v1/projects", json={"name": "Good project"}, headers=headers)
    assert r.status_code == 200


def test_safe_methods_are_never_blocked(signed_in: TestClient) -> None:
    assert signed_in.get("/api/v1/me", headers={"Origin": "https://evil.example"}).status_code == 200


@pytest.mark.parametrize("origin,host,allowed,ok", [
    ("https://app.example", "app.example", (), True),
    ("https://app.example:8443", "app.example:8443", (), True),
    ("https://evil.example", "app.example", (), False),
    ("https://ui.example", "api.example", ("https://ui.example",), True),
    ("null", "app.example", (), False),
])
def test_origin_rule_unit(origin: str, host: str, allowed: tuple[str, ...], ok: bool) -> None:
    assert csrf.origin_allowed(origin, host, frozenset(allowed)) is ok
