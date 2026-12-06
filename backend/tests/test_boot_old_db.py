"""HANDOFF 2.B reliability: the server boots from an empty database and from an older database file (missing columns,
missing tables, missing indexes), repairs it at start and answers without a 500. Each case runs in its own process
because the engine and settings are fixed when the app is imported."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text

from app.models import Base

BACKEND = Path(__file__).resolve().parents[1]
PROBE = r"""
import json
from fastapi.testclient import TestClient
from app.main import app
out = {}
with TestClient(app) as c:
    out["healthz"] = c.get("/healthz").status_code
    out["readyz"] = c.get("/readyz").status_code
    out["identify"] = c.post("/api/v1/identify", json={"name": "Old Db Owner", "email": "old-db@example.com"}).status_code
    out["bootstrap"] = c.get("/api/v1/bootstrap?lang=en").status_code
    d = c.post("/api/v1/demo/load?mode=live")
    out["demo"] = d.status_code
    pid = d.json().get("project_id")
    out["projects"] = c.get("/api/v1/projects").status_code
    out["items"] = c.get(f"/api/v1/projects/{pid}/items").status_code
    out["packages"] = c.get(f"/api/v1/projects/{pid}/packages").status_code
    nf = c.get("/api/v1/definitely-not-a-route")
    out["unknown_route"] = [nf.status_code, nf.headers.get("content-type", "")]
    bad = c.post("/api/v1/identify", content=b"{not json", headers={"content-type": "application/json"})
    out["bad_body"] = [bad.status_code, bad.headers.get("content-type", "")]
    missing = c.get("/api/v1/projects/" + "0" * 32 + "/items")
    out["missing_project"] = [missing.status_code, missing.headers.get("content-type", "")]
print("RESULT " + json.dumps(out))
"""


def _boot(db_path: Path, tmp_path: Path) -> dict[str, Any]:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_path.as_posix()}", "STORAGE_DIR": str(tmp_path / "storage"),
           "OUTBOX_DIR": str(tmp_path / "outbox"), "DEMO_TEMPLATE": "off", "DEMO_PREWARM": "off", "WARMUP": "off",
           "LLM_MODE": "off", "PDESK_ENV_FILE": "none", "AUTH_REQUIRED": "false", "SCHEDULER": "off", "LOG_LEVEL": "WARNING",
           "SESSION_SECRET": "x" * 40, "APP_ENV": "dev"}
    done = subprocess.run([sys.executable, "-c", PROBE], cwd=BACKEND, env={**env, "PYTHONPATH": str(BACKEND)},
                          capture_output=True, text=True, timeout=600)
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("RESULT ")), "")
    assert line, f"the server did not start: {done.stderr[-2000:]}"
    return json.loads(line[len("RESULT "):])


def _assert_healthy(out: dict[str, Any]) -> None:
    assert out["healthz"] == 200 and out["readyz"] == 200
    assert out["identify"] == 200 and out["bootstrap"] == 200
    assert out["demo"] == 200 and out["projects"] == 200 and out["items"] == 200 and out["packages"] == 200
    assert out["unknown_route"][0] == 404 and "json" in out["unknown_route"][1]
    assert out["bad_body"][0] == 422 and "json" in out["bad_body"][1]
    assert out["missing_project"][0] in (403, 404) and "json" in out["missing_project"][1]


def test_boots_from_an_empty_database(tmp_path: Path) -> None:
    _assert_healthy(_boot(tmp_path / "fresh.db", tmp_path))


def test_boots_from_an_older_database_file(tmp_path: Path) -> None:
    """An older file: nullable columns missing on three tables, a whole table missing, hot indexes missing."""
    db = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE items DROP COLUMN install_days"))
        conn.execute(text("DROP INDEX IF EXISTS ix_agent_runs_project_subject_started"))
        conn.execute(text("DROP INDEX IF EXISTS ix_items_package_id"))
        conn.execute(text("DROP TABLE geo_points"))
    for table, column in (("users", "password_hash"), ("documents", "storage_key")):
        cols = {c["name"] for c in inspect(engine).get_columns(table)}
        if column in cols and any(c["name"] == column and c["nullable"] for c in inspect(engine).get_columns(table)):
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table}" DROP COLUMN "{column}"'))
    engine.dispose()

    _assert_healthy(_boot(db, tmp_path))

    check = create_engine(f"sqlite:///{db.as_posix()}")
    names = {i["name"] for t in inspect(check).get_table_names() for i in inspect(check).get_indexes(t)}
    assert "install_days" in {c["name"] for c in inspect(check).get_columns("items")}
    assert "geo_points" in inspect(check).get_table_names()
    assert "ix_agent_runs_project_subject_started" in names and "ix_items_package_id" in names
    check.dispose()


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_probes_answer_without_a_session(path: str) -> None:
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        assert c.get(path).status_code == 200
