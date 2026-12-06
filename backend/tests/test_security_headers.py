"""W8: security response headers (CSP, nosniff, referrer, permissions, framing, HSTS on https) and locked CORS."""
from __future__ import annotations

import base64
import hashlib

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.testclient import TestClient

from app.main import app
from app.security import headers as sh
from app.security.cors import allowed_origins

INLINE = "<!doctype html><html><head><script>self.__next_f=[]</script><script src=\"/_next/a.js\"></script></head>" \
         "<body><script>console.log(1)</script></body></html>"


def _sha(js: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(js.encode()).digest()).decode() + "'"


def _mini_app() -> FastAPI:
    mini = FastAPI()

    @mini.get("/page")
    def page() -> HTMLResponse:
        return HTMLResponse(INLINE)

    @mini.get("/data")
    def data() -> JSONResponse:
        return JSONResponse({"ok": True})

    @mini.get("/framed")
    def framed() -> HTMLResponse:
        return HTMLResponse("<p>x</p>", headers={"X-Frame-Options": "SAMEORIGIN"})

    sh.install(mini)
    return mini


def test_inline_script_hashes_cover_only_inline_scripts() -> None:
    hashes = sh.inline_script_hashes(INLINE)
    assert hashes == [_sha("self.__next_f=[]"), _sha("console.log(1)")]


def test_html_gets_a_hash_based_csp_without_unsafe_inline_scripts() -> None:
    with TestClient(_mini_app()) as c:
        r = c.get("/page")
    csp = r.headers["content-security-policy"]
    script_src = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
    assert "'unsafe-inline'" not in script_src and "'unsafe-eval'" not in script_src
    assert _sha("self.__next_f=[]") in script_src and _sha("console.log(1)") in script_src
    for directive in ("default-src 'self'", "object-src 'none'", "base-uri 'self'", "frame-ancestors 'none'", "form-action 'self'"):
        assert directive in csp
    assert r.text == INLINE                                         # body untouched


def test_api_responses_get_a_locked_down_csp_and_baseline_headers() -> None:
    with TestClient(_mini_app()) as c:
        r = c.get("/data")
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in r.headers["permissions-policy"] and "geolocation=()" in r.headers["permissions-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert "strict-transport-security" not in r.headers              # plain http: no HSTS


def test_hsts_only_over_https() -> None:
    with TestClient(_mini_app(), base_url="https://testserver") as c:
        r = c.get("/data")
    assert r.headers["strict-transport-security"].startswith("max-age=")


def test_hsts_when_a_trusted_proxy_says_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    with TestClient(_mini_app()) as c:
        r = c.get("/data", headers={"X-Forwarded-Proto": "https"})
    assert "strict-transport-security" in r.headers


def test_forwarded_proto_is_ignored_without_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    with TestClient(_mini_app()) as c:
        r = c.get("/data", headers={"X-Forwarded-Proto": "https"})
    assert "strict-transport-security" not in r.headers


def test_existing_header_values_set_by_a_route_win() -> None:
    with TestClient(_mini_app()) as c:
        r = c.get("/framed")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"


def test_real_app_sets_headers_on_api_and_ui() -> None:
    with TestClient(app) as c:
        api = c.get("/api/v1/public/welcome")
        ui = c.get("/")
    for r in (api, ui):
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" in r.headers
    assert "frame-ancestors 'none'" in ui.headers["content-security-policy"]


# ------------------------------------------------------------------ CORS
def test_allowed_origins_parse_and_refuse_wildcards(monkeypatch: pytest.MonkeyPatch) -> None:
    assert allowed_origins("http://localhost:3000, https://desk.example.com ,") == ["http://localhost:3000", "https://desk.example.com"]
    assert allowed_origins("*") == []
    assert allowed_origins("https://a.example, *, null") == ["https://a.example"]


def test_cors_preflight_allows_only_configured_origins() -> None:
    allowed = allowed_origins()[0]
    with TestClient(app) as c:
        ok = c.options("/api/v1/me", headers={"Origin": allowed, "Access-Control-Request-Method": "GET"})
        bad = c.options("/api/v1/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        simple = c.get("/api/v1/public/welcome", headers={"Origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == allowed
    assert ok.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in bad.headers
    assert "access-control-allow-origin" not in simple.headers
