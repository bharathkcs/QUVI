"""W9: liveness, readiness (database + migrations at head + storage writable) on the root paths."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import app
from app.observability import probes

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_healthz_is_liveness_only(client):
    # Act
    r = client.get("/healthz")
    # Assert
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["cache-control"] == "no-store"


def test_readyz_reports_every_check(client):
    r = client.get("/readyz")
    body = r.json()
    assert r.status_code == 200, body
    assert body["status"] == "ready"
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["storage"]["ok"] is True
    assert body["checks"]["migrations"]["status"] in ("head", "unversioned")


def test_readyz_503_when_storage_not_writable(client, monkeypatch):
    monkeypatch.setattr(probes, "check_storage", lambda: probes.Check(ok=False, detail="read-only"))
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["status"] == "not_ready"
    assert r.json()["checks"]["storage"] == {"ok": False, "detail": "read-only"}


def test_readyz_503_when_database_down(client, monkeypatch):
    monkeypatch.setattr(probes, "check_database", lambda: probes.Check(ok=False, detail="OperationalError"))
    assert client.get("/readyz").status_code == 503


def test_readyz_503_when_migrations_behind_and_required(client, monkeypatch):
    monkeypatch.setattr(probes, "migration_status", lambda: probes.MigrationState(status="behind", current="abc", head="def"))
    monkeypatch.setenv("READY_REQUIRE_MIGRATIONS", "true")
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["checks"]["migrations"]["status"] == "behind"


def test_unversioned_schema_is_not_ready_when_migrations_required(client, monkeypatch):
    monkeypatch.setattr(probes, "migration_status", lambda: probes.MigrationState(status="unversioned", current=None, head="def"))
    monkeypatch.setenv("READY_REQUIRE_MIGRATIONS", "true")
    assert client.get("/readyz").status_code == 503
    monkeypatch.setenv("READY_REQUIRE_MIGRATIONS", "false")
    assert client.get("/readyz").status_code == 200


def test_storage_probe_writes_and_removes_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    from app.config import get_settings
    get_settings.cache_clear()
    try:
        result = probes.check_storage()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert result.ok is True
    assert list((tmp_path / "store").iterdir()) == []


def _alembic(url: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": url}
    done = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr


def test_migration_status_head_behind_unversioned():
    url = f"sqlite:///{tempfile.mkdtemp()}/mig_state.db"
    engine = create_engine(url)
    assert probes.migration_status_for(engine).status == "unversioned"
    _alembic(url, "upgrade", "head")
    state = probes.migration_status_for(engine)
    assert state.status == "head" and state.current == state.head
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '2d3e387799af'"))
    assert probes.migration_status_for(engine).status == "behind"
    engine.dispose()


def test_probes_do_not_depend_on_the_feature_flag_database_lookups(client, monkeypatch):
    """Liveness must stay 200 while the database is down, or the platform restarts a healthy container in a loop."""
    from sqlalchemy.exc import OperationalError

    from app import runtime_config

    def db_down(*_a, **_k):
        raise OperationalError("select", {}, Exception("connection refused"))
    monkeypatch.setattr(runtime_config, "get", db_down)
    monkeypatch.setattr(probes, "check_database", lambda: probes.Check(ok=False, detail="OperationalError"))
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503
