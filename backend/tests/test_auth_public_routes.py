"""W1: the explicit list of PUBLIC routes. Every other route needs a signed-in user (or the admin flag).

If this test fails because you added a route, either give it `Depends(current_user)` / `Depends(admin)` or, if it truly
must be public, add it to PUBLIC with a reason. Nothing becomes public by accident.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import app

AUTH_DEPENDENCIES = {"current_user", "admin", "writer"}

PUBLIC: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/auth/login"): "the login itself",
    ("POST", "/api/v1/auth/guest"): "starts a read-only demo session (rate-limited per IP)",
    ("POST", "/api/v1/auth/forgot-password"): "emails a reset code to someone who cannot sign in",
    ("POST", "/api/v1/auth/reset-password"): "sets a new password with the emailed code",
    ("POST", "/api/v1/auth/logout"): "clears the cookie; harmless without one",
    ("GET", "/api/v1/bootstrap"): "boot bundle: public config, strings, announcements; projects only for the signed-in caller",
    ("GET", "/api/v1/auth/session"): "says whether anyone is signed in (null when not); no data beyond the caller's own profile",
    ("POST", "/api/v1/logout"): "old alias of logout",
    ("POST", "/api/v1/identity/switch"): "old alias of logout",
    ("POST", "/api/v1/identify"): "dev/test only: 404 unless AUTH_REQUIRED=false",
    ("POST", "/api/v1/identity/start"): "dev/test only: 404 unless AUTH_REQUIRED=false",
    ("GET", "/api/v1/public/welcome"): "login-screen notice and privacy link",
    ("GET", "/api/v1/portal/{token}"): "vendor bid link, authorised by its unguessable token",
    ("GET", "/api/v1/portal/{token}/files/{document_id}"): "vendor bid link (token)",
    ("POST", "/api/v1/portal/{token}/submit"): "vendor bid link (token)",
    ("POST", "/api/v1/portal/{token}/question"): "vendor bid link (token)",
    ("GET", "/api/v1/runtime-config"): "public UI flags (feature switches, no secrets)",
    ("POST", "/api/v1/t"): "anonymous page-view beacon (rate limited)",
    ("GET", "/api/v1/healthz"): "liveness probe",
    ("GET", "/api/v1/readyz"): "readiness probe",
    ("GET", "/api/v1/i18n/{lang}"): "UI strings for the login screen",
    ("GET", "/api/v1/announcements/active"): "banner shown before login",
    ("GET", "/api/v1/proof"): "public proof page (synthetic evidence only)",
    ("GET", "/console/{token}"): "old secret-URL console: 404 unless AUTH_REQUIRED=false",
    ("GET", "/console"): "admin console page: 404 unless the signed-in user is an admin",
    ("GET", "/admin"): "admin console page (main address): 404 unless the signed-in user is an admin",
    ("GET", "/admin/"): "admin console page (main address): 404 unless the signed-in user is an admin",
    ("GET", "/health"): "container health check",
    ("GET", "/healthz"): "liveness probe (W9)",
    ("GET", "/readyz"): "readiness probe (W9)",
    ("GET", "/metrics"): "Prometheus scrape, off unless enabled; internal network only (W9)",
    ("GET", "/b/{token}"): "vendor portal page (token)",
    ("GET", "/privacy"): "privacy notice",
    ("GET", "/"): "static UI shell",
}


def _dependency_names(dependant: Any) -> set[str]:
    names: set[str] = set()
    for sub in dependant.dependencies:
        names.add(getattr(sub.call, "__name__", ""))
        names |= _dependency_names(sub)
    return names


def _walk(routes: list[Any], prefix: str = "") -> Iterator[tuple[str, APIRoute]]:
    for r in routes:
        if hasattr(r, "original_router"):                         # FastAPI >= 0.16x lazily included routers
            yield from _walk(r.original_router.routes, prefix + (getattr(r.include_context, "prefix", "") or ""))
        elif isinstance(r, APIRoute):
            yield prefix + r.path, r


def _public_routes() -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for path, route in _walk(app.routes):
        if not _dependency_names(route.dependant) & AUTH_DEPENDENCIES:
            out |= {(m, path) for m in route.methods if m != "HEAD"}
    return out


def test_every_route_needs_auth_except_the_explicit_public_list() -> None:
    unexpected = sorted(_public_routes() - set(PUBLIC))
    assert unexpected == [], f"routes without an auth dependency that are not in PUBLIC: {unexpected}"


def test_public_list_has_no_stale_entries() -> None:
    stale = sorted(set(PUBLIC) - _public_routes())
    assert stale == [], f"PUBLIC lists routes that no longer exist or now need auth: {stale}"


@pytest.mark.usefixtures("auth_on")
@pytest.mark.parametrize("method,path", [("GET", "/api/v1/projects"), ("GET", "/api/v1/me"), ("POST", "/api/v1/projects"),
                                         ("POST", "/api/v1/auth/change-password"), ("GET", "/api/v1/decisions/pending")])
def test_protected_routes_answer_401_without_a_session(method: str, path: str) -> None:
    with TestClient(app) as c:
        assert c.request(method, path, json={}).status_code == 401
