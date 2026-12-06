"""W8: rate limits on upload, ask and MCP; request-body size cap before any upload is read into memory."""
from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import ratelimit
from app.security import limits


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMITS", "on")
    ratelimit.reset()


def _app(rules: tuple[limits.Rule, ...] = limits.API_RULES, max_body: int | None = None) -> FastAPI:
    mini = FastAPI()

    @mini.post("/api/v1/ask")
    def ask() -> dict[str, bool]:
        return {"ok": True}

    @mini.post("/api/v1/projects/{pid}/documents")
    async def upload(pid: str, request: Request) -> dict[str, int]:
        return {"n": len(await request.body())}

    @mini.get("/api/v1/projects")
    def projects() -> list[str]:
        return []

    mini.add_middleware(limits.RateLimitMiddleware, rules=rules)
    mini.add_middleware(limits.BodySizeLimitMiddleware, max_bytes=max_body or limits.max_request_bytes())
    return mini


def test_rule_table_covers_ask_upload_and_mcp() -> None:
    names = {r.name for r in limits.API_RULES} | {r.name for r in limits.MCP_RULES}
    assert {"ask", "upload", "mcp"} <= names
    up = next(r for r in limits.API_RULES if r.name == "upload")
    for path in ("/api/v1/projects/p1/documents", "/api/v1/projects/p1/files", "/api/v1/packages/k/bids/upload",
                 "/api/v1/items/i/submittals", "/api/v1/projects/p/datasheets", "/api/v1/intake/email", "/api/v1/demo/upload",
                 "/api/v1/portal/tok/submit"):
        assert up.matches("POST", path), path
    assert not up.matches("GET", "/api/v1/projects/p1/documents")


def test_ask_is_limited_per_client_with_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_ASK_PER_MIN", "3")
    with TestClient(_app()) as c:
        codes = [c.post("/api/v1/ask").status_code for _ in range(4)]
        r = c.post("/api/v1/ask")
        other = c.get("/api/v1/projects")
    assert codes == [200, 200, 200, 429]
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert r.headers["content-type"].startswith("application/problem+json") and r.json()["type"] == "rate_limited"
    assert other.status_code == 200                                     # unlimited routes are untouched


def test_limits_are_per_signed_in_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_ASK_PER_MIN", "2")
    with TestClient(_app()) as a, TestClient(_app()) as b:
        a.cookies.set("pd_uid", "user-a")
        b.cookies.set("pd_uid", "user-b")
        assert [a.post("/api/v1/ask").status_code for _ in range(3)] == [200, 200, 429]
        assert b.post("/api/v1/ask").status_code == 200


def test_switch_off_disables_the_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMITS", "off")
    monkeypatch.setenv("RATE_LIMIT_ASK_PER_MIN", "1")
    with TestClient(_app()) as c:
        assert {c.post("/api/v1/ask").status_code for _ in range(3)} == {200}


def test_upload_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_UPLOAD_PER_MIN", "2")
    with TestClient(_app()) as c:
        codes = [c.post("/api/v1/projects/p/documents", content=b"x").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_oversized_body_is_refused_with_413_by_content_length() -> None:
    with TestClient(_app(max_body=1000)) as c:
        r = c.post("/api/v1/projects/p/documents", content=b"x" * 1001)
        ok = c.post("/api/v1/projects/p/documents", content=b"x" * 1000)
    assert r.status_code == 413 and r.json()["type"] == "payload_too_large"
    assert ok.status_code == 200 and ok.json() == {"n": 1000}


def test_oversized_chunked_body_is_cut_off() -> None:
    def gen() -> object:
        for _ in range(5):
            yield b"y" * 400
    with TestClient(_app(max_body=1000)) as c:
        r = c.post("/api/v1/projects/p/documents", content=gen())
    assert r.status_code == 413


def test_default_cap_follows_intake_max_file_mb() -> None:
    from app.config import get_settings
    assert limits.max_request_bytes() >= get_settings().intake_max_file_mb * 1024 * 1024


def test_real_app_has_limits_installed() -> None:
    from app.main import app
    names = [m.cls.__name__ for m in app.user_middleware]  # type: ignore[attr-defined]
    assert "RateLimitMiddleware" in names and "BodySizeLimitMiddleware" in names


def test_mcp_http_transport_is_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    import app.mcp_server as mcp_server
    monkeypatch.setenv("RATE_LIMIT_MCP_PER_MIN", "2")
    mini = Starlette(routes=[Route("/mcp", lambda r: PlainTextResponse("ok"), methods=["POST"])])
    limits.install_mcp(mini)
    with TestClient(mini) as c:
        assert [c.post("/mcp").status_code for _ in range(3)] == [200, 200, 429]
    import inspect
    assert "install_mcp(app)" in inspect.getsource(mcp_server.main)
