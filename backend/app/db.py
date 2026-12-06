from __future__ import annotations

from collections.abc import Iterator
import logging
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base

# W9 pool settings (PostgreSQL). pre_ping drops connections the server closed (restarts, idle timeouts on managed hosts);
# recycle stays below the common 30-minute proxy idle limit.
# W13: pool_size + max_overflow must exceed FastAPI's 40 threadpool workers. A request holds its session's connection while
# short side sessions (ml_models lookup, usage write, llm_calls) take a second one; with 10 + 20 = 30, 50 concurrent users
# (load test) left every thread holding one connection and waiting for another until the 30 s pool timeout.
PG_MAX_OVERFLOW = 40
PG_POOL_RECYCLE_SECONDS = 1800
PG_POOL_TIMEOUT_SECONDS = 30
SQLITE_BUSY_TIMEOUT_MS = 30000
# W13: on-disk SQLite keeps this many idle connections and opens more on demand (no overflow cap, so no checkout timeout).
# A request that holds a connection for a long write (demo load runs every agent) also opens short side sessions
# (usage logging, ml_models lookup, llm_calls); with SQLAlchemy's default 5 + 10 cap, 50 concurrent users exhausted the
# pool and every request failed with "QueuePool limit ... reached" after 30 s. SQLite has no server connection limit.
SQLITE_POOL_SIZE = 64          # above FastAPI's 40 threadpool workers, each of which may also hold a side session
# Arbitrary constant shared by every migration runner: pg_advisory_lock(MIGRATION_LOCK_KEY) serialises `alembic upgrade`
# when several replicas start at once (W9 "Alembic upgrade on start with a lock").
MIGRATION_LOCK_KEY = 727_301_559_001


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def engine_options(url: str, *, pool_size: int) -> dict[str, Any]:
    """create_engine keyword arguments for the URL's dialect."""
    if _is_sqlite(url):
        return {"connect_args": {"check_same_thread": False}}
    return {"pool_pre_ping": True, "pool_size": pool_size, "max_overflow": PG_MAX_OVERFLOW,
            "pool_recycle": PG_POOL_RECYCLE_SECONDS, "pool_timeout": PG_POOL_TIMEOUT_SECONDS}


def _sqlite_on_disk(url: str) -> bool:
    return ":memory:" not in url and url.rstrip("/") not in ("sqlite:", "sqlite+pysqlite:")


def sqlite_pool_options(url: str) -> dict[str, Any]:
    """Pool settings for an on-disk SQLite file: a reusable core and unbounded overflow (see SQLITE_POOL_SIZE).
    In-memory SQLite keeps SQLAlchemy's default single-connection pool, which these options do not apply to."""
    if not _is_sqlite(url) or not _sqlite_on_disk(url):
        return {}
    return {"pool_size": SQLITE_POOL_SIZE, "max_overflow": -1}


def install_sqlite_pragmas(engine: Engine, url: str) -> None:
    """Foreign keys on; a busy timeout so writers wait instead of failing; WAL + synchronous=NORMAL for on-disk files.

    A long write (for example loading the demo project) must not lock out every reader: WAL lets reads continue during a
    write. synchronous=NORMAL is the documented safe pairing with WAL (no corruption on crash; at most the last commit lost
    on power loss) and removes an fsync per commit, which was the main write-contention cost under load."""
    on_disk = _sqlite_on_disk(url)

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")
        dbapi_conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
        if on_disk:
            dbapi_conn.execute("PRAGMA journal_mode=WAL")
            dbapi_conn.execute("PRAGMA synchronous=NORMAL")


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    url = settings.database_url
    opts = {**engine_options(url, pool_size=settings.db_pool_size), **sqlite_pool_options(url)}
    engine = create_engine(url, future=True, echo=settings.db_echo, **opts)
    if _is_sqlite(url):
        install_sqlite_pragmas(engine, url)
    return engine


@contextmanager
def migration_lock(conn: Connection) -> Iterator[None]:
    """Hold a session-level advisory lock on PostgreSQL for the duration; SQLite serialises writers itself."""
    if conn.dialect.name != "postgresql":
        yield
        return
    conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
    try:
        yield
    finally:
        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK_KEY})


# Objects the models cannot declare (generated column, HNSW and GIN indexes). Same statements as migration e6b57818ce57,
# made idempotent, so a PostgreSQL database built by create_all (dev, tests) can run keyword + vector search too.
PG_SQL_ONLY_DDL = (
    "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED",
    "CREATE INDEX IF NOT EXISTS ix_chunks_tsv ON chunks USING gin (tsv)",
    "CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) "
    "WITH (m = 16, ef_construction = 64)",
)


def add_missing_columns(engine: Engine) -> list[str]:
    """Self-heal an older dev database: add (never drop or alter) nullable columns the models have and the tables lack.

    `create_all` skips tables that already exist, so a database made by an earlier version would fail with "no column named X".
    Alembic-managed databases are already at head, so this is a no-op there. Returns the `table.column` names it added.
    """
    added: list[str] = []
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name in have or not col.nullable:
                continue
            ddl_type = col.type.compile(dialect=engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl_type}'))
            added.append(f"{table.name}.{col.name}")
    if added:
        logging.getLogger("pdesk").warning("db self-heal: added missing columns %s", ", ".join(added))
    return added


def add_missing_indexes(engine: Engine) -> list[str]:
    """Self-heal an older dev database: create (never drop) indexes the models declare and the tables lack.
    `create_all` skips existing tables entirely, so a file made before an index existed stayed slow. Returns the names added."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    added: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        have = {i["name"] for i in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name and index.name not in have:
                index.create(engine, checkfirst=True)
                added.append(index.name)
    if added:
        logging.getLogger("pdesk").warning("db self-heal: created missing indexes %s", ", ".join(added))
    return added


def init_db() -> None:
    # Production schema comes from `alembic upgrade head` (run on start); create_all is the dev/test path and a no-op after it.
    engine = get_engine()
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    add_missing_indexes(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for ddl in PG_SQL_ONLY_DDL:
                conn.execute(text(ddl))


def get_session() -> Iterator[Session]:
    factory = sessionmaker(get_engine(), expire_on_commit=False)
    with factory() as session:
        yield session


# X-06 hash chain on passport_events and X-03 decision records: session hooks registered on import
import app.trust.audit_chain  # noqa: E402,F401
import app.trust.decisions  # noqa: E402,F401
