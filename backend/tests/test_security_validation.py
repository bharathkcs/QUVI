"""W8 / OWASP A03-A04: every request body is a pydantic model (or typed form/file fields); no endpoint takes a raw
dict, list or Request JSON; every admin write is audited."""
from __future__ import annotations

import inspect
from collections.abc import Callable

from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.main import app
from app.security.route_inventory import api_routes

ROUTES = api_routes(app.routes)
TYPED_FORM_FIELDS = {"File", "Form"}
AUDIT_MARKERS = ("AuditLog(", "set_value(", "_set(", "_apply(", "audit_admin(")


def test_every_json_body_is_a_pydantic_model() -> None:
    loose = []
    for info in ROUTES:
        for b in info.route.dependant.body_params:
            ann = b.field_info.annotation
            if type(b.field_info).__name__ in TYPED_FORM_FIELDS:
                continue
            if not (isinstance(ann, type) and issubclass(ann, BaseModel)):
                loose.append(f"{info.method} {info.path}: {b.name}: {ann}")
    assert not loose, f"bodies without a schema: {loose}"


def test_no_endpoint_parses_request_json_by_hand() -> None:
    raw = []
    for info in ROUTES:
        src = inspect.getsource(info.route.endpoint)
        params = inspect.signature(info.route.endpoint).parameters
        if "request.json()" in src or "request.body()" in src or any(f"json.loads({p})" in src for p in params):
            raw.append(info.endpoint_name)
    assert not raw, f"hand-parsed bodies (use a pydantic model): {raw}"


def test_every_admin_write_is_audited() -> None:
    missing = []
    for info in ROUTES:
        if "writer" not in info.dependencies:
            continue
        src = inspect.getsource(info.route.endpoint)
        if not any(m in src for m in AUDIT_MARKERS):
            missing.append(f"{info.method} {info.path}")
    assert not missing, f"admin writes without an audit row: {missing}"


def test_intake_email_meta_is_schema_validated() -> None:
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Meta Tester", "email": "meta.w8@example.com"}).status_code == 200
        bad_json = c.post("/api/v1/intake/email?meta=not-json")
        missing = c.post('/api/v1/intake/email?meta={"project_id": "x"}')
    assert bad_json.status_code == 422 and missing.status_code == 422


def test_admin_cache_flush_and_config_import_are_audited(auth_on: None, login: Callable[..., object]) -> None:
    with TestClient(app) as c:
        login(c, "boss@example.com")
        assert c.post("/api/v1/admin/cache/flush").status_code == 200
        bad = c.post("/api/v1/admin/config/import", json=["not", "a", "mapping"])
        trail = c.get("/api/v1/admin/audit").json()
    assert bad.status_code == 422
    assert any(a["action"] == "cache.flush" for a in trail)
