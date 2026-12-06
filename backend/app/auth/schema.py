"""Bring an older local database up to the W1 user columns.

Production and CI use Alembic (`b1a7c0de0008`). Local dev and tests build tables with `create_all`, which never
alters an existing table, so a developer's older `pdesk.db` would miss the new columns. This adds only the missing
nullable/defaulted columns (additive, no data touched) and is a no-op on an up-to-date schema.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

log = logging.getLogger("app.auth")

_TS = "{ts}"
USER_COLUMNS: dict[str, str] = {
    "password_hash": "VARCHAR(200)",
    "password_set_at": _TS,
    "failed_attempts": "INTEGER NOT NULL DEFAULT 0",
    "first_failed_at": _TS,
    "locked_until": _TS,
}


def ensure_user_auth_columns(engine: Engine) -> list[str]:
    """Add any missing W1 column to `users`. Returns the names added."""
    insp = inspect(engine)
    if "users" not in insp.get_table_names():
        return []
    have = {c["name"] for c in insp.get_columns("users")}
    missing = [name for name in USER_COLUMNS if name not in have]
    if not missing:
        return []
    ts = "TIMESTAMP" if engine.dialect.name == "sqlite" else "TIMESTAMP WITH TIME ZONE"
    with engine.begin() as conn:
        for name in missing:                                   # names and types come from the constant above only
            conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {USER_COLUMNS[name].format(ts=ts)}"))
    log.info("added login columns to users: %s", ", ".join(missing))
    return missing
