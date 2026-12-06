"""W13: the web export is served compressed, hashed assets are cached for a year, and the live-update stream is never
compressed (a gzip buffer would hold events back)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app


def _a_static_js() -> str | None:
    root = Path(main.WEB_OUT) / "_next" / "static" / "chunks"
    big = sorted((p for p in root.glob("*.js") if p.stat().st_size > 4096), key=lambda p: p.stat().st_size) if root.exists() else []
    return f"/_next/static/chunks/{big[-1].name}" if big else None


@pytest.mark.skipif(not main.USE_WEB or _a_static_js() is None, reason="web export not built (npm run build)")
def test_static_js_is_gzipped_and_immutable() -> None:
    url = _a_static_js()
    with TestClient(app) as c:
        r = c.get(url, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"
    assert "immutable" in r.headers.get("cache-control", "")


def test_json_is_compressed_when_large_and_asked_for() -> None:
    with TestClient(app) as c:
        r = c.get("/api/v1/i18n/en", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    if len(r.content) >= 1024:
        assert r.headers.get("content-encoding") == "gzip"


def test_event_stream_is_not_in_the_gzip_list() -> None:
    from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES
    assert "text/event-stream" in DEFAULT_EXCLUDED_CONTENT_TYPES
    assert any(m.cls.__name__ == "GZipMiddleware" for m in app.user_middleware)


@pytest.mark.skipif(not main.USE_WEB, reason="web export not built (npm run build)")
def test_compressed_page_still_lists_its_inline_script_hashes() -> None:
    """Regression: with gzip inside the security-headers layer the CSP was built from compressed bytes and listed no
    hashes, so the browser blocked every inline bootstrap script."""
    with TestClient(app) as c:
        r = c.get("/", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert "'sha256-" in r.headers.get("content-security-policy", "")
