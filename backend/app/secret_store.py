"""Secrets saved in the admin console (encrypted in the database), readable by background code.

A key pasted in the console (for example a new OPENAI_API_KEY) takes effect within a few seconds, with no edit to the
environment and no redeploy. A console secret wins over the environment variable of the same name.
"""
from __future__ import annotations

import logging
import time

from app.errors import DB_ERRORS

log = logging.getLogger("secret_store")
TTL_SECONDS = 5.0
_cache: dict[str, tuple[float, str | None]] = {}


def _read(name: str) -> str | None:
    from cryptography.fernet import InvalidToken
    from sqlalchemy.orm import sessionmaker

    from app.api.admin_support import read_secret
    from app.db import get_engine

    try:
        with sessionmaker(get_engine())() as db:
            return read_secret(db, name)
    except DB_ERRORS:
        log.warning("console secret %s unreadable (database)", name, exc_info=True)
    except InvalidToken:
        log.warning("console secret %s cannot be decrypted (the encryption key changed); set it again", name)
    return None


def console_secret(name: str) -> str | None:
    """The value saved in the console under `name`, or None. Never logged."""
    hit = _cache.get(name)
    if hit and time.monotonic() - hit[0] < TTL_SECONDS:
        return hit[1]
    value = _read(name) or None
    _cache[name] = (time.monotonic(), value)
    return value


def forget(name: str | None = None) -> None:
    """Drop the cached value(s) after a console change."""
    if name is None:
        _cache.clear()
    else:
        _cache.pop(name, None)
