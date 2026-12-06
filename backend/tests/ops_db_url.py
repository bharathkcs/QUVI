"""W9: the database URL for this test process.

SQLite (default): a fresh file in the process's own temp dir, so pytest-xdist workers never share a database.
PostgreSQL (TEST_DATABASE_URL=postgresql+psycopg://...): used as is for a serial run; under xdist each worker gets its own
copy `<db>_<worker>` (created with pgvector, dropped and recreated per run) so workers never see each other's rows."""
from __future__ import annotations

import os


def _worker_db(url: str, worker: str) -> str:
    import psycopg
    base, _, name = url.rpartition("/")
    worker_name = f"{name}_{worker}"
    plain_base = base.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(f"{plain_base}/{name}", autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{worker_name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{worker_name}"')
    with psycopg.connect(f"{plain_base}/{worker_name}", autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    return f"{base}/{worker_name}"


def database_url_for_process(tmp_dir: str) -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_dir}/test.db"
    worker = os.getenv("PYTEST_XDIST_WORKER")
    if worker and url.startswith("postgresql"):
        return _worker_db(url, worker)
    return url

