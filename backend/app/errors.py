"""Named exception groups for the places that fall back instead of failing (W7: no broad `except Exception`).

Each tuple lists what a dependency actually raises when it is unreachable or misconfigured, so a fallback catches
those and nothing else; a programming error still surfaces.
"""
from __future__ import annotations

import sqlite3

import psycopg
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

# Redis client calls: protocol/connection errors from redis-py plus socket-level failures.
REDIS_ERRORS: tuple[type[Exception], ...] = (RedisError, OSError)

# Database reads/writes behind an optional feature (cost meter, config lookups, step logs).
DB_ERRORS: tuple[type[Exception], ...] = (SQLAlchemyError,)

# Raw DBAPI drivers (LangGraph checkpointers open their own sqlite3/psycopg connections), plus a missing optional module.
DRIVER_ERRORS: tuple[type[Exception], ...] = (ImportError, OSError, sqlite3.Error, psycopg.Error)

__all__ = ["DB_ERRORS", "DRIVER_ERRORS", "REDIS_ERRORS", "RedisError", "SQLAlchemyError"]
