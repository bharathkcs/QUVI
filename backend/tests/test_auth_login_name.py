"""Create-account form: POST /auth/login accepts an optional `name`, used only when the email is new."""
from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")
LOGIN = "/api/v1/auth/login"


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _email() -> str:
    return f"name-{uuid.uuid4().hex[:10]}@example.com"


def test_new_account_keeps_the_typed_name(client: TestClient) -> None:
    r = client.post(LOGIN, json={"email": _email(), "password": "1234", "name": "  Priya Raman  "})
    assert r.status_code == 200
    assert r.json()["created"] is True
    assert r.json()["name"] == "Priya Raman"


def test_name_is_optional_and_falls_back_to_the_email(client: TestClient) -> None:
    email = _email()
    r = client.post(LOGIN, json={"email": email, "password": "1234"})
    assert r.status_code == 200
    assert r.json()["name"] == email.split("@")[0].replace("-", " ").title()


def test_too_short_or_control_only_name_falls_back(client: TestClient) -> None:
    r = client.post(LOGIN, json={"email": _email(), "password": "1234", "name": "\x00\x07 "})
    assert r.status_code == 200
    assert r.json()["name"].startswith("Name ")


def test_name_does_not_rename_an_existing_account(client: TestClient) -> None:
    email = _email()
    assert client.post(LOGIN, json={"email": email, "password": "1234", "name": "First Name"}).status_code == 200
    client.post("/api/v1/auth/logout")
    r = client.post(LOGIN, json={"email": email, "password": "1234", "name": "Someone Else"})
    assert r.status_code == 200
    assert r.json()["created"] is False
    assert r.json()["name"] == "First Name"


def test_overlong_name_is_rejected(client: TestClient) -> None:
    r = client.post(LOGIN, json={"email": _email(), "password": "1234", "name": "x" * 81})
    assert r.status_code == 422
