"""llm_calls rows are recorded on SQLite even while the calling request holds the write lock."""
import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import get_engine, init_db
from app.llm import router
from app.models import LlmCall


def _row(cid):
    with sessionmaker(get_engine())() as db:
        return db.scalar(select(LlmCall).where(LlmCall.id == cid))


def _record():
    return router._record(None, "test.prompt", "FAST", "openai/gpt-4.1-mini", "v1", 0.0, router.Usage(tokens_in=10, tokens_out=5),
                          12, 0.0, "hash", True, False, None)


@pytest.fixture
def sqlite_engine():
    engine = get_engine()
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite-specific lock handling")
    init_db()
    return engine


def test_recorded_immediately_without_contention(sqlite_engine):
    cid = _record()
    assert cid and _row(cid) is not None


def test_recorded_after_lock_released(sqlite_engine):
    conn = sqlite_engine.raw_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")                # simulate a request holding the write transaction
        started = time.monotonic()
        cid = _record()
        assert cid and time.monotonic() - started < 3  # does not block the request for the full retry window
    finally:
        conn.rollback()
        conn.close()
    for _ in range(80):
        if _row(cid) is not None:
            break
        time.sleep(0.25)
    assert _row(cid) is not None
