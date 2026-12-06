"""Run the backend test suite against a real PostgreSQL 16 + pgvector (W9).

Docker is not needed: the dev-only `pgserver` package ships an embedded PostgreSQL with pgvector.
    backend/.venv/Scripts/python -m pip install pgserver          (dev only, never a runtime dependency)
    python scripts/pg_test.py                                     whole suite on Postgres
    python scripts/pg_test.py -- tests/test_migrations.py -x      any pytest arguments after `--`
    python scripts/pg_test.py --workers 4                         parallel (pytest-xdist; one database per worker)
    python scripts/pg_test.py --url postgresql+psycopg://u:p@host:5432/postgres   use an existing server (CI service)

It creates two fresh databases (suite + migration round trip), enables pgvector, exports TEST_DATABASE_URL and
TEST_MIGRATION_URL (read by backend/tests/conftest.py and tests/test_migrations.py) and runs pytest from backend/.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
SUITE_DB_PREFIX = "pdesk_test"
MIGRATION_DB_PREFIX = "pdesk_mig"
DRIVER = "postgresql+psycopg"


def _plain(url: str) -> str:
    """psycopg wants postgresql://; SQLAlchemy wants postgresql+psycopg://."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _with_db(url: str, name: str) -> str:
    base = url.rsplit("/", 1)[0]
    return f"{base}/{name}"


def _driver_url(url: str) -> str:
    return url.replace("postgresql://", f"{DRIVER}://", 1) if url.startswith("postgresql://") else url


def create_database(admin_url: str, name: str) -> str:
    """Create database `name` with pgvector and return its SQLAlchemy URL."""
    import psycopg
    with psycopg.connect(_plain(admin_url), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        conn.execute(f'CREATE DATABASE "{name}"')
    db_url = _with_db(_plain(admin_url), name)
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    return _driver_url(db_url)


def drop_database(admin_url: str, name: str) -> None:
    import psycopg
    with psycopg.connect(_plain(admin_url), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def worker_databases(admin_url: str, name: str) -> list[str]:
    """Per-worker copies made by backend/tests/ops_db_url.py under pytest-xdist (`<name>_gw0`, ...)."""
    import psycopg
    with psycopg.connect(_plain(admin_url), autocommit=True) as conn:
        rows = conn.execute("SELECT datname FROM pg_database WHERE datname LIKE %s", (rf"{name}\_gw%",)).fetchall()
    return [str(r[0]) for r in rows]


def start_embedded(data_dir: Path) -> tuple[Any, str]:
    """Start (or reuse) an embedded PostgreSQL in `data_dir`; returns (server handle, admin URL)."""
    try:
        import pgserver
    except ImportError as exc:
        raise SystemExit("pgserver is not installed: backend/.venv/Scripts/python -m pip install pgserver") from exc
    server = pgserver.get_server(data_dir, cleanup_mode="stop")  # type: ignore[attr-defined]  # untyped dev-only package
    return server, server.get_uri()


def run_suite(admin_url: str, pytest_args: list[str], workers: int) -> int:
    tag = uuid.uuid4().hex[:6]
    suite_db, mig_db = f"{SUITE_DB_PREFIX}_{tag}", f"{MIGRATION_DB_PREFIX}_{tag}"
    env = {**os.environ, "TEST_DATABASE_URL": create_database(admin_url, suite_db),
           "TEST_MIGRATION_URL": create_database(admin_url, mig_db), "TEST_PG_ADMIN_URL": _driver_url(_plain(admin_url)),
           "LLM_MODE": "off"}
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *pytest_args]
    if workers > 1:
        args += ["-n", str(workers)]
    started = time.perf_counter()
    try:
        code = subprocess.run(args, cwd=BACKEND, env=env, check=False).returncode
    finally:
        for name in (*worker_databases(admin_url, suite_db), suite_db, mig_db):
            drop_database(admin_url, name)
    sys.stdout.write(f"\n[pg_test] PostgreSQL suite finished in {time.perf_counter() - started:.0f}s, exit {code}\n")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="admin URL of an existing PostgreSQL server (skips the embedded server)")
    parser.add_argument("--data-dir", help="embedded server data directory (default: a temp dir, reused per user)")
    parser.add_argument("--workers", type=int, default=1, help="pytest-xdist workers (each gets its own database)")
    parser.add_argument("pytest_args", nargs="*", help="arguments passed to pytest (put them after --)")
    ns = parser.parse_args(argv)
    if ns.url:
        return run_suite(ns.url, ns.pytest_args, ns.workers)
    data_dir = Path(ns.data_dir or Path(tempfile.gettempdir()) / "pdesk_pgserver")
    server, admin_url = start_embedded(data_dir)
    try:
        return run_suite(admin_url, ns.pytest_args, ns.workers)
    finally:
        server.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
