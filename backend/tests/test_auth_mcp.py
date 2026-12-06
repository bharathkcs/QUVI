"""W1 MCP scoping: every tool call acts as MCP_USER_EMAIL; it can only reach that user's projects (role checked per call)."""
from __future__ import annotations

import uuid
from collections.abc import Callable

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from app.config import get_settings
from app.main import app
from app.mcp_server import mcp

pytestmark = pytest.mark.usefixtures("auth_on")


async def _call(tool: str, args: dict[str, object]) -> tuple[bool, str]:
    async with Client(mcp) as s:
        r = await s.call_tool(tool, args, raise_on_error=False) if _accepts_raise_flag() else await s.call_tool(tool, args)
        text = r.content[0].text if r.content else ""
        return bool(getattr(r, "is_error", False) or getattr(r, "isError", False)), text


def _accepts_raise_flag() -> bool:
    import inspect
    return "raise_on_error" in inspect.signature(Client.call_tool).parameters


def _call_sync(tool: str, args: dict[str, object]) -> tuple[bool, str]:
    try:
        return anyio.run(_call, tool, args)
    except Exception as e:  # noqa: BLE001  some mcp versions raise the tool error instead of returning it
        return True, str(e)


@pytest.fixture
def owned(login: Callable[..., object]) -> tuple[str, str, str]:
    owner, stranger = (f"{t}-{uuid.uuid4().hex[:8]}@example.com" for t in ("mcp-owner", "mcp-stranger"))
    with TestClient(app) as c:
        login(c, owner)
        pid = c.post("/api/v1/projects", json={"name": "MCP scoped project"}).json()["id"]
    with TestClient(app) as c:
        login(c, stranger)
    return pid, owner, stranger


def test_mcp_user_reaches_own_project(owned: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    pid, owner, _ = owned
    monkeypatch.setattr(get_settings(), "mcp_user_email", owner)
    is_error, text = _call_sync("list_packages", {"project_id": pid})
    assert not is_error, text


def test_mcp_user_cannot_reach_another_users_project(owned: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    pid, _, stranger = owned
    monkeypatch.setattr(get_settings(), "mcp_user_email", stranger)
    is_error, text = _call_sync("list_packages", {"project_id": pid})
    assert is_error and "not found" in text.lower()


def test_mcp_without_a_configured_user_fails_closed(owned: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    pid, _, _ = owned
    monkeypatch.setattr(get_settings(), "mcp_user_email", "")
    is_error, text = _call_sync("list_packages", {"project_id": pid})
    assert is_error and "MCP_USER_EMAIL" in text


def test_mcp_viewer_cannot_create_invites(owned: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch,
                                          login: Callable[..., object]) -> None:
    pid, owner, stranger = owned
    with TestClient(app) as c:
        login(c, owner)
        assert c.post(f"/api/v1/projects/{pid}/members", json={"email": stranger, "role": "viewer"}).status_code == 200
    monkeypatch.setattr(get_settings(), "mcp_user_email", stranger)
    assert _call_sync("list_packages", {"project_id": pid})[0] is False
    is_error, text = _call_sync("create_bid_invites", {"project_id": pid, "package_code": "X", "vendors": [], "deadline": "2027-01-01"})
    assert is_error and "view-only" in text.lower()
