"""W1 roles: owner / approver / viewer per project, invites by email, award needs owner or approver, no cross-user reads."""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("auth_on")


def _email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
def team(login: Callable[..., object]) -> Iterator[dict[str, object]]:
    """An owner with the demo project, plus an approver, a viewer and a stranger, each with their own browser."""
    names = ("owner", "approver", "viewer", "stranger")
    clients = {n: TestClient(app).__enter__() for n in names}
    emails = {n: _email(n) for n in names}
    for n in names:
        login(clients[n], emails[n])
    pid = clients["owner"].post("/api/v1/projects/demo").json()["id"]
    for role in ("approver", "viewer"):
        r = clients["owner"].post(f"/api/v1/projects/{pid}/members", json={"email": emails[role], "role": role})
        assert r.status_code == 200, r.text
    yield {"pid": pid, "clients": clients, "emails": emails}
    for c in clients.values():
        c.__exit__(None, None, None)


def _award_id(client: TestClient, pid: str) -> str:
    pending = client.get("/api/v1/decisions/pending", params={"project_id": pid}).json()
    return next(d["id"] for d in pending if d["type"] == "award")


def test_another_user_cannot_read_my_project(team: dict) -> None:
    c, pid = team["clients"], team["pid"]
    assert c["stranger"].get(f"/api/v1/projects/{pid}").status_code == 404
    assert c["stranger"].get(f"/api/v1/projects/{pid}/items").status_code == 404
    assert pid not in {p["id"] for p in c["stranger"].get("/api/v1/projects").json()}


def test_members_see_the_project_with_their_role(team: dict) -> None:
    c, pid = team["clients"], team["pid"]
    for role in ("owner", "approver", "viewer"):
        listed = {p["id"]: p for p in c[role].get("/api/v1/projects").json()}
        assert listed[pid]["role"] == role
        assert c[role].get(f"/api/v1/projects/{pid}/items").status_code == 200
    members = {m["email"]: m["role"] for m in c["viewer"].get(f"/api/v1/projects/{pid}/members").json()}
    assert members[team["emails"]["owner"]] == "owner" and members[team["emails"]["viewer"]] == "viewer"


def test_viewer_cannot_award(team: dict) -> None:
    c, pid = team["clients"], team["pid"]
    did = _award_id(c["owner"], pid)
    r = c["viewer"].post("/api/v1/decisions", json={"decision_id": did, "chosen": "Someone Else"})
    assert r.status_code == 403
    assert "owner or approver" in r.json()["title"]


def test_approver_passes_the_role_check_for_awards(team: dict) -> None:
    c, pid = team["clients"], team["pid"]
    did = _award_id(c["owner"], pid)
    r = c["approver"].post("/api/v1/decisions", json={"decision_id": did, "chosen": "Not The Recommended Vendor"})
    assert r.status_code == 422                 # past the role gate; stopped only by "give a reason" (no side effects)


def test_viewer_is_read_only_but_can_ask(team: dict) -> None:
    c, pid = team["clients"], team["pid"]
    assert c["viewer"].delete(f"/api/v1/projects/{pid}").status_code == 403
    assert c["viewer"].post("/api/v1/ask", json={"project_id": pid, "question": "Which vendor is recommended?"}).status_code != 403


def test_only_the_owner_manages_members_and_deletes(team: dict) -> None:
    c, pid, e = team["clients"], team["pid"], team["emails"]
    assert c["approver"].post(f"/api/v1/projects/{pid}/members", json={"email": _email("x"), "role": "viewer"}).status_code == 403
    assert c["approver"].delete(f"/api/v1/projects/{pid}").status_code == 403
    assert c["owner"].post(f"/api/v1/projects/{pid}/members", json={"email": _email("x"), "role": "boss"}).status_code == 422
    viewer_id = next(m["user_id"] for m in c["owner"].get(f"/api/v1/projects/{pid}/members").json() if m["email"] == e["viewer"])
    assert c["owner"].delete(f"/api/v1/projects/{pid}/members/{viewer_id}").status_code == 200
    assert c["viewer"].get(f"/api/v1/projects/{pid}").status_code == 404


def test_owner_role_cannot_be_removed_or_reassigned(team: dict) -> None:
    c, pid, e = team["clients"], team["pid"], team["emails"]
    owner_id = c["owner"].get("/api/v1/me").json()["id"]
    assert c["owner"].delete(f"/api/v1/projects/{pid}/members/{owner_id}").status_code == 409
    assert c["owner"].post(f"/api/v1/projects/{pid}/members", json={"email": e["owner"], "role": "viewer"}).status_code == 409


def test_invite_needs_an_existing_account_so_no_one_can_claim_it(team: dict, login: Callable[..., object]) -> None:
    c, pid = team["clients"], team["pid"]
    newcomer = _email("new")
    r = c["owner"].post(f"/api/v1/projects/{pid}/members", json={"email": newcomer, "role": "viewer"})
    assert r.status_code == 404 and "sign in once" in r.json()["title"]
    with TestClient(app) as fresh:
        login(fresh, newcomer, "4321")
        assert fresh.get(f"/api/v1/projects/{pid}").status_code == 404                  # no access was waiting to be claimed
    assert c["owner"].post(f"/api/v1/projects/{pid}/members", json={"email": newcomer, "role": "viewer"}).status_code == 200
