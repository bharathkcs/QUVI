"""While a long background job (open the bids, compare them) holds SQLite's single write lock, ordinary page requests must
keep working: the 'last seen' stamp and the usage counter wait for the job instead of failing, and a real write that
still meets the lock gets a plain 503 'try again' message, never a 500 (owner report 2026-12-08)."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import jobs
from app.db import get_engine
from app.main import app


@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Lock Tester", "email": "lock@example.com"})
        yield client


def test_writer_busy_is_true_only_while_a_job_runs() -> None:
    if get_engine().dialect.name != "sqlite":
        pytest.skip("SQLite only: on PostgreSQL row locks make writer_busy() always False")
    assert jobs.writer_busy() is False
    with jobs.writing():
        assert jobs.writer_busy() is True
    assert jobs.writer_busy() is False


def test_pages_load_while_a_job_holds_the_lock(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(*_a: object, **_k: object) -> None:
        raise OperationalError("UPDATE users", {}, Exception("database is locked"))
    with jobs.writing():
        monkeypatch.setattr("sqlalchemy.orm.Session.commit", locked)   # any write would fail, as under the lock
        monkeypatch.setattr("app.deps._last_seen_stale", lambda *_a: True)
        r = c.get("/api/v1/me")
    assert r.status_code == 200


def test_usage_rows_are_kept_while_busy_and_written_after(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main
    main._PENDING_USAGE.clear()
    with jobs.writing():
        main._queue_usage({"path": "/api/v1/x", "method": "GET", "status": 200})
        assert len(main._PENDING_USAGE) == 1
    assert main._take_pending_usage() == [{"path": "/api/v1/x", "method": "GET", "status": 200}]
    assert main._PENDING_USAGE == []


def test_pending_usage_is_capped() -> None:
    from app import main
    main._PENDING_USAGE.clear()
    for i in range(main.PENDING_USAGE_MAX + 50):
        main._queue_usage({"path": f"/{i}"})
    assert len(main._PENDING_USAGE) == main.PENDING_USAGE_MAX
    main._PENDING_USAGE.clear()


def _handle(err: str) -> object:
    from starlette.requests import Request
    from app.main import _database_busy
    req = Request({"type": "http", "method": "POST", "path": "/api/v1/packages/x/bids", "headers": [], "query_string": b""})
    return asyncio.run(_database_busy(req, OperationalError("INSERT", {}, Exception(err))))


def test_a_write_that_meets_the_lock_gets_a_plain_503() -> None:
    r = _handle("database is locked")
    assert r.status_code == 503 and r.headers.get("retry-after")
    body = json.loads(r.body)
    assert "try again" in body["title"].lower() and "locked" not in body["title"].lower()


def test_other_database_errors_stay_500_without_details() -> None:
    r = _handle("no such table: secret_table")
    assert r.status_code == 500 and b"secret_table" not in r.body
