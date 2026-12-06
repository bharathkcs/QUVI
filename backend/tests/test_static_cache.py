"""HANDOFF 2.B: cache headers on the static web files."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import USE_WEB, app, static_cache_control


@pytest.mark.parametrize(("path", "expected"), [
    ("index.html", "no-cache"),
    ("items/index.html", "no-cache"),
    ("__next.items.__PAGE__.txt", "no-cache"),
    ("logo.png", "public, max-age=86400"),
    ("icons/a.SVG", "public, max-age=86400"),
    ("i18n/ta.json", "public, max-age=86400"),
])
def test_cache_policy_by_file_type(path: str, expected: str) -> None:
    assert static_cache_control(path) == expected


@pytest.mark.skipif(not USE_WEB, reason="web export not built")
def test_served_html_revalidates_with_an_etag() -> None:
    with TestClient(app) as c:
        r = c.get("/index.html")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and r.headers.get("etag")
        again = c.get("/index.html", headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304
