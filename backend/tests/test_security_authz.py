"""W8 / OWASP A01: table-driven authorization over EVERY route of the app.

1. Unauthenticated: every route outside the explicit PUBLIC allowlist answers 401, 403 or 404.
2. Another user (IDOR): user A owns the demo project; user B hits every route with A's real ids in the path,
   query and body and must get 401/403/404, and no response to B may contain one of A's ids.

The suite logs in through POST /api/v1/auth/login (W1) when that route exists and sets AUTH_REQUIRED=true for
itself; before W1 lands it falls back to /api/v1/identify."""
from __future__ import annotations

import re
import secrets
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Union, get_args, get_origin

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db import get_engine
from app.main import app
from app.security.route_inventory import RouteInfo, api_routes

DENIED = {401, 403, 404}
# Reachable without a user session, on purpose. Anything not listed here must deny an anonymous caller.
PUBLIC: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/identify"): "dev/test sign-in (W1: off when AUTH_REQUIRED=true)",
    ("POST", "/api/v1/identity/start"): "dev/test sign-in alias",
    ("POST", "/api/v1/auth/login"): "W1 login screen",
    ("POST", "/api/v1/auth/guest"): "read-only demo session (no sign-up)",
    ("POST", "/api/v1/auth/forgot-password"): "forgot password: email a code",
    ("POST", "/api/v1/auth/reset-password"): "forgot password: reset with the code",
    ("POST", "/api/v1/auth/logout"): "clears the cookie; harmless without one",
    ("GET", "/api/v1/bootstrap"): "boot bundle (public config + strings; projects only for the caller)",
    ("GET", "/api/v1/auth/session"): "signed-in state for the login screen (null when anonymous)",
    ("POST", "/api/v1/logout"): "clears the cookie; harmless without one",
    ("POST", "/api/v1/identity/switch"): "logout alias",
    ("GET", "/api/v1/public/welcome"): "login page notice",
    ("GET", "/api/v1/runtime-config"): "public UI switches (no secrets)",
    ("POST", "/api/v1/t"): "analytics beacon",
    ("GET", "/api/v1/healthz"): "liveness probe",
    ("GET", "/api/v1/readyz"): "readiness probe",
    ("GET", "/api/v1/i18n/{lang}"): "UI strings",
    ("GET", "/api/v1/announcements/active"): "banner text",
    ("GET", "/api/v1/proof"): "public proof page (synthetic evaluation numbers)",
    ("GET", "/health"): "container health check",
    ("GET", "/healthz"): "W9 liveness probe",
    ("GET", "/readyz"): "W9 readiness probe",
    ("GET", "/privacy"): "privacy notice",
    ("GET", "/"): "static UI shell",
    ("GET", "/b/{token}"): "vendor portal shell (capability URL, data needs the token)",
}
# Capability-URL routes: no session, but a 256-bit token in the path. A wrong token must be denied.
TOKEN_ROUTES = ("/api/v1/portal/{token}", "/b/{token}", "/console/{token}")
# Never call these in a loop: an SSE stream never ends.
STREAMING = {("GET", "/api/v1/events/stream")}
PASSWORD = "correct horse 42"


def _routes() -> list[RouteInfo]:
    return api_routes(app.routes)


def _has_route(method: str, path: str) -> bool:
    return any(r.method == method and r.path == path for r in _routes())


@pytest.fixture(scope="module", autouse=True)
def _auth_required() -> Iterator[None]:
    """AUTH_REQUIRED=true for this module (W1 reads it from the cached settings object)."""
    from app import ratelimit
    settings = get_settings()
    old = getattr(settings, "auth_required", None)
    if old is not None:
        settings.auth_required = True
    ratelimit.reset()
    yield
    if old is not None:
        settings.auth_required = old
    ratelimit.reset()


def _login(c: TestClient, email: str) -> None:
    if _has_route("POST", "/api/v1/auth/login"):
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    else:
        r = c.post("/api/v1/identify", json={"name": "Security Tester", "email": email})
    assert r.status_code == 200, r.text
    csrf = next((v for k, v in c.cookies.items() if "csrf" in k.lower()), None)
    if csrf:                                                     # W1 double-submit token, when present
        c.headers["X-CSRF-Token"] = csrf


def _fill(path: str, values: dict[str, str]) -> str:
    return re.sub(r"\{([^}:]+)(?::[^}]+)?\}", lambda m: values.get(m.group(1), "zz" + secrets.token_hex(8)), path)


# ------------------------------------------------------------------ 1. anonymous caller
def _anon_cases() -> list[RouteInfo]:
    return [r for r in _routes() if (r.method, r.path) not in PUBLIC and (r.method, r.path) not in STREAMING]


@pytest.mark.parametrize("info", _anon_cases(), ids=lambda r: f"{r.method} {r.path}")
def test_anonymous_caller_is_denied(info: RouteInfo) -> None:
    with TestClient(app) as c:
        url = _fill(info.path, {"token": secrets.token_urlsafe(32), "page": "1"})
        r = c.request(info.method, url, **_request_kwargs(info, {}))       # a well-formed body, so 422 cannot mask the check
    assert r.status_code in DENIED, f"{info.method} {info.path} answered {r.status_code} to an anonymous caller"


def test_public_allowlist_has_no_stale_entries_for_core_routes() -> None:
    present = {(r.method, r.path) for r in _routes()}
    core = {k for k in PUBLIC if not k[1].startswith("/api/v1/auth/") and k[1] not in ("/api/v1/identify", "/api/v1/identity/start")}
    assert core <= present, f"allowlisted but gone: {sorted(core - present)}"


@pytest.mark.parametrize("path", TOKEN_ROUTES)
def test_capability_routes_deny_a_wrong_token(path: str) -> None:
    with TestClient(app) as c:
        r = c.get(path.replace("{token}", secrets.token_urlsafe(32)))
    if path == "/b/{token}":
        assert r.status_code in (200, 404)                  # static shell only; its data call is the portal API
    else:
        assert r.status_code in DENIED


# ------------------------------------------------------------------ 2. another user (IDOR)
def _a_ids(project_id: str) -> dict[str, str]:
    from app.models import (AgentRun, Alert, Bid, Clarification, Decision, Document, EvidenceRow, Invite, Item, OutboxEvent,
                            Package, Project, Vendor)
    with sessionmaker(get_engine())() as db:
        p = db.get(Project, project_id)
        assert p is not None
        pkg = db.scalar(select(Package).where(Package.project_id == p.id))
        item = db.scalar(select(Item).where(Item.project_id == p.id))
        doc = db.scalar(select(Document).where(Document.project_id == p.id))
        ids: dict[str, str | None] = {
            "project_id": p.id, "pid": p.id, "uid": p.created_by,
            "package_id": pkg.id if pkg else None, "package_code": pkg.code if pkg else None,
            "item_id": item.id if item else None, "item_code": item.code if item else None,
            "doc_id": doc.id if doc else None, "document_id": doc.id if doc else None,
            "filename": doc.filename if doc else None,
            "vendor_id": db.scalar(select(Vendor.id).where(Vendor.project_id == p.id)),
            "decision_id": db.scalar(select(Decision.id).where(Decision.project_id == p.id)),
            "run_id": db.scalar(select(AgentRun.id).where(AgentRun.project_id == p.id)),
            "aid": db.scalar(select(Alert.id).where(Alert.project_id == p.id)),
            "event_id": db.scalar(select(OutboxEvent.id).where(OutboxEvent.project_id == p.id)),
            "evidence_id": db.scalar(select(EvidenceRow.id).where(EvidenceRow.doc_id == (doc.id if doc else ""))),
            "bid_id": db.scalar(select(Bid.id).join(Package, Package.id == Bid.package_id).where(Package.project_id == p.id)),
            "cid": db.scalar(select(Clarification.id).join(Package, Package.id == Clarification.package_id)
                             .where(Package.project_id == p.id)),
            "invite_id": db.scalar(select(Invite.id).join(Package, Package.id == Invite.package_id).where(Package.project_id == p.id)),
        }
    return {k: v for k, v in ids.items() if v}


BODY_ALIASES = {"spec_document_id": "doc_id", "submittal_document_id": "doc_id", "object_id": "item_id", "subject": "package_code",
                "session_id": "session_id"}
FIELD_SAMPLES: dict[str, Any] = {"code": "PKG-SEC", "object_table": "items", "field": "category", "role": "viewer",
                                "email": "someone.else@example.com", "password": "correct horse 43"}
SECRET_IDS = ("project_id", "package_id", "item_id", "doc_id", "decision_id", "run_id", "vendor_id")


def _sample(annotation: Any, name: str, ids: dict[str, str]) -> Any:
    key = BODY_ALIASES.get(name, name)
    if key in ids:
        return ids[key]
    if name in FIELD_SAMPLES:
        return FIELD_SAMPLES[name]
    origin = get_origin(annotation)
    if origin is Union or type(annotation).__name__ == "UnionType":
        return _sample(next(a for a in get_args(annotation) if a is not type(None)), name, ids)
    if origin is Literal:
        return get_args(annotation)[0]
    if origin in (list, tuple, set):
        return []
    if origin is dict or annotation is dict:
        return {}
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _body_for(annotation, ids)
    return _scalar(annotation)


def _scalar(annotation: Any) -> Any:
    if annotation is bool:
        return False
    if annotation is int:
        return 1
    if annotation is float:
        return 1.0
    if annotation is datetime:
        return (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    if annotation is date:
        return date.today().isoformat()
    return "sample text"


def _body_for(model: type[BaseModel], ids: dict[str, str]) -> dict[str, Any]:
    return {n: _sample(f.annotation, n, ids) for n, f in model.model_fields.items() if f.is_required() or n in ids
            or BODY_ALIASES.get(n, n) in ids}


def _request_kwargs(info: RouteInfo, ids: dict[str, str]) -> dict[str, Any]:
    dep = info.route.dependant
    kwargs: dict[str, Any] = {"params": {q.name: _sample(q.field_info.annotation, q.name, ids) for q in dep.query_params
                                         if q.name in ids or q.field_info.is_required()}}
    files = [b for b in dep.body_params if type(b.field_info).__name__ == "File"]
    forms = [b for b in dep.body_params if type(b.field_info).__name__ == "Form"]
    if files or forms:
        kwargs["data"] = {b.name: str(_sample(b.field_info.annotation, b.name, ids)) for b in forms}
        kwargs["files"] = [(b.name, ("x.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")) for b in files]
    elif dep.body_params:
        model = dep.body_params[0].field_info.annotation
        kwargs["json"] = _body_for(model, ids) if isinstance(model, type) and issubclass(model, BaseModel) else {}
    return kwargs


def _references_a(info: RouteInfo, ids: dict[str, str]) -> bool:
    names = set(re.findall(r"\{([^}:]+)", info.path)) | {q.name for q in info.route.dependant.query_params}
    for b in info.route.dependant.body_params:
        ann = b.field_info.annotation
        names |= set(ann.model_fields) if isinstance(ann, type) and issubclass(ann, BaseModel) else {b.name}
    return any(BODY_ALIASES.get(n, n) in ids and BODY_ALIASES.get(n, n) in SECRET_IDS + ("pid", "aid", "cid", "event_id", "evidence_id",
                                                                                       "invite_id", "document_id", "uid")
               for n in names)


@pytest.fixture(scope="module")
def two_users() -> Iterator[tuple[TestClient, dict[str, str]]]:
    with TestClient(app) as a, TestClient(app) as b:
        _login(a, f"owner.{secrets.token_hex(4)}@example.com")
        project = a.post("/api/v1/projects/demo")
        assert project.status_code == 200, project.text
        pid = project.json()["id"]
        pkg = a.get(f"/api/v1/projects/{pid}/packages").json()[0]["id"]
        a.post(f"/api/v1/packages/{pkg}/clarifications", json={"question": "Is the busbar copper?"})
        a.post(f"/api/v1/packages/{pkg}/invites", json={"vendors": [{"name": "Vendor Q", "email": "q@vendor-q.example"}],
                                                        "deadline": (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()})
        ask = a.post("/api/v1/ask", json={"project_id": pid, "question": "Who is the cheapest compliant bidder?"})
        ids = _a_ids(pid)
        if ask.status_code == 200 and ask.json().get("session_id"):
            ids["session_id"] = ask.json()["session_id"]
        _login(b, f"intruder.{secrets.token_hex(4)}@example.com")
        yield b, ids


def _cross_cases() -> list[RouteInfo]:
    return [r for r in _routes() if (r.method, r.path) not in PUBLIC and (r.method, r.path) not in STREAMING
            and not r.path.startswith("/api/v1/admin") and not r.path.startswith("/console/")
            and not r.path.startswith("/api/v1/portal/") and r.path != "/b/{token}"]


@pytest.mark.parametrize("info", _cross_cases(), ids=lambda r: f"{r.method} {r.path}")
def test_other_user_cannot_reach_owner_data(info: RouteInfo, two_users: tuple[TestClient, dict[str, str]]) -> None:
    b, ids = two_users
    url = _fill(info.path, ids | {"page": "1", "code": "A3", "provider": "gmail", "lang": "en"})
    r = b.request(info.method, url, **_request_kwargs(info, ids))
    leaked = [k for k in SECRET_IDS if k in ids and ids[k] in r.text]
    assert not leaked, f"{info.method} {info.path} leaked {leaked} of another user's project to user B"
    if _references_a(info, ids):
        assert r.status_code in DENIED, f"{info.method} {info.path} answered {r.status_code} to another user: {r.text[:200]}"


def test_admin_routes_deny_a_signed_in_non_admin(two_users: tuple[TestClient, dict[str, str]]) -> None:
    b, ids = two_users
    for info in _routes():
        if not info.path.startswith("/api/v1/admin") or (info.method, info.path) in STREAMING:
            continue
        r = b.request(info.method, _fill(info.path, ids), **({"json": {}} if info.method in ("POST", "PUT", "PATCH") else {}))
        assert r.status_code in DENIED, f"{info.method} {info.path} answered {r.status_code} to a non-admin user"
