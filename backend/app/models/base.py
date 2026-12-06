"""Declarative base, id/time helpers and shared column types for every model module.

Primary keys are uuid4 hex strings for now (spec calls for UUIDv7; swap the
`new_id` factory). `passport_events` is append-only by convention: nothing in
the app updates or deletes rows.
"""
from __future__ import annotations
from collections.abc import Iterable
from typing import Any

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


EMBEDDING_DIM = 1024


class Embedding(TypeDecorator[Any]):
    """vector(1024) with pgvector on PostgreSQL; a JSON list elsewhere (SQLite dev/test)."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            try:
                from pgvector.sqlalchemy import Vector
                return dialect.type_descriptor(Vector(EMBEDDING_DIM))
            except ImportError:                                       # pragma: no cover
                pass
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Iterable[float] | None, dialect: Any) -> list[float] | None:
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value: Iterable[float] | None, dialect: Any) -> list[float] | None:
        if value is None:
            return None
        return [float(x) for x in value]
