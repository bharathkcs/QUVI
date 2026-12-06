"""Readiness probes (W9): database reachable, schema at the Alembic head, storage writable."""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import get_engine

log = logging.getLogger("pdesk.observability")
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROBE_PREFIX = ".readyz-"


@dataclass(frozen=True)
class Check:
    ok: bool
    detail: str = "ok"


@dataclass(frozen=True)
class MigrationState:
    status: str                       # head | behind | unversioned | unknown | error
    current: str | None
    head: str | None


@lru_cache
def _script_dir() -> ScriptDirectory:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(cfg)


def alembic_heads() -> tuple[str, ...]:
    return tuple(sorted(_script_dir().get_heads()))


def check_database() -> Check:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        log.warning("readyz: database check failed: %s", type(exc).__name__)
        return Check(ok=False, detail=type(exc).__name__)
    return Check(ok=True)


def migration_status_for(engine: Engine) -> MigrationState:
    heads = alembic_heads()
    head = heads[0] if len(heads) == 1 else ",".join(heads)
    try:
        with engine.connect() as conn:
            current = tuple(sorted(MigrationContext.configure(conn).get_current_heads()))
    except SQLAlchemyError as exc:
        log.warning("readyz: migration check failed: %s", type(exc).__name__)
        return MigrationState(status="error", current=None, head=head)
    if not current:
        return MigrationState(status="unversioned", current=None, head=head)
    cur = ",".join(current)
    if current == heads:
        return MigrationState(status="head", current=cur, head=head)
    known = _known_revisions()
    return MigrationState(status="behind" if set(current) <= known else "unknown", current=cur, head=head)


def _known_revisions() -> frozenset[str]:
    return frozenset(rev.revision for rev in _script_dir().walk_revisions())


def migration_status() -> MigrationState:
    return migration_status_for(get_engine())


def check_storage() -> Check:
    """Local storage: create and delete a probe file. Object storage: the backend's own health call."""
    from botocore.exceptions import BotoCoreError, ClientError

    from app.storage import storage
    try:
        backend = storage()
    except (BotoCoreError, ClientError, RuntimeError, OSError, ValueError) as exc:  # unreachable / misconfigured: not-ready, never a 500
        log.warning("readyz: storage backend unavailable: %s: %s", type(exc).__name__, exc)
        return Check(ok=False, detail=f"unavailable ({type(exc).__name__}); check STORAGE_BACKEND / S3_* settings")
    if backend.name != "local":
        state = backend.health()
        return Check(ok=state == "ok", detail=str(state))
    root = Path(get_settings().storage_dir)
    probe = root / f"{PROBE_PREFIX}{uuid.uuid4().hex}"
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as exc:
        log.warning("readyz: storage not writable: %s", type(exc).__name__)
        return Check(ok=False, detail=f"not writable ({type(exc).__name__})")
    return Check(ok=True)
