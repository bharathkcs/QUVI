"""Injectable clock so lockout windows are testable without sleeping (`app.dependency_overrides[get_clock]`)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_clock() -> Clock:
    """FastAPI dependency returning the clock; tests override it with a fake."""
    return utc_now


def as_utc(value: datetime) -> datetime:
    """SQLite drops tz info on read; every stored time is UTC, so a naive value is read as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
