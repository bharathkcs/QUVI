"""W9: error-tracking hook (off by default), engine/pool options, SQLite pragmas, migration lock."""
from __future__ import annotations

import os
import sys
import tempfile
import types

import pytest
from sqlalchemy import create_engine, text

from app import db as dbmod
from app.observability import errors


def test_error_hook_off_without_dsn(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert errors.init_error_tracking() is False


def test_error_hook_inits_sdk_without_pii(monkeypatch):
    calls: list[dict[str, object]] = []
    fake = types.ModuleType("sentry_sdk")
    fake.init = lambda **kw: calls.append(kw)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake)
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    monkeypatch.setenv("APP_ENV", "staging")
    assert errors.init_error_tracking() is True
    assert calls[0]["dsn"] == "https://public@example.invalid/1"
    assert calls[0]["send_default_pii"] is False
    assert calls[0]["environment"] == "staging"


def test_error_hook_tolerates_missing_sdk(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "sentry_sdk", None)       # import raises ImportError
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    assert errors.init_error_tracking() is False
    assert "sentry_sdk is not installed" in caplog.text


def test_engine_options_postgres_pool():
    opts = dbmod.engine_options("postgresql+psycopg://u:p@h/db", pool_size=7)
    assert opts["pool_pre_ping"] is True
    assert opts["pool_size"] == 7
    assert opts["max_overflow"] == dbmod.PG_MAX_OVERFLOW
    assert opts["pool_recycle"] == dbmod.PG_POOL_RECYCLE_SECONDS


def test_engine_options_sqlite_threads():
    opts = dbmod.engine_options("sqlite:///x.db", pool_size=7)
    assert opts["connect_args"] == {"check_same_thread": False}
    assert "pool_size" not in opts


def test_sqlite_file_db_uses_wal_and_normal_sync():
    url = f"sqlite:///{tempfile.mkdtemp()}/wal.db"
    engine = create_engine(url, **dbmod.engine_options(url, pool_size=5))
    dbmod.install_sqlite_pragmas(engine, url)
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA synchronous")).scalar() == 1          # NORMAL
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    engine.dispose()


def test_migration_lock_is_noop_on_sqlite():
    engine = create_engine("sqlite://")
    with engine.connect() as conn, dbmod.migration_lock(conn):
        assert conn.execute(text("select 1")).scalar() == 1


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL", "").startswith("postgresql"), reason="needs PostgreSQL")
def test_migration_lock_excludes_a_second_runner():
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    with engine.connect() as first, dbmod.migration_lock(first):
        with engine.connect() as second:
            got = second.execute(text("select pg_try_advisory_lock(:k)"), {"k": dbmod.MIGRATION_LOCK_KEY}).scalar()
            assert got is False
    with engine.connect() as third:
        assert third.execute(text("select pg_try_advisory_lock(:k)"), {"k": dbmod.MIGRATION_LOCK_KEY}).scalar() is True
        third.execute(text("select pg_advisory_unlock(:k)"), {"k": dbmod.MIGRATION_LOCK_KEY})
    engine.dispose()
