"""Per-email brute-force lockout: 5 wrong tries inside 15 minutes lock the account for 15 minutes.

A 4-digit PIN has only 10 000 values, so this throttle (plus the per-IP limit in `limits`) is what makes it safe
enough: at most 5 guesses per 15 minutes per email, about 480 a day.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Protocol

from app.auth.clock import as_utc

MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_DURATION = timedelta(minutes=15)


class Lockable(Protocol):
    failed_attempts: int
    first_failed_at: datetime | None
    locked_until: datetime | None


def retry_after_seconds(user: Lockable, now: datetime) -> int | None:
    """Seconds until the account unlocks, or None when it is not locked."""
    if user.locked_until is None:
        return None
    remaining = (as_utc(user.locked_until) - now).total_seconds()
    return math.ceil(remaining) if remaining > 0 else None


def record_failure(user: Lockable, now: datetime) -> bool:
    """Count one wrong password. Returns True when this failure locks the account."""
    window_open = user.first_failed_at is not None and now - as_utc(user.first_failed_at) < FAILURE_WINDOW
    if not window_open:
        user.first_failed_at, user.failed_attempts = now, 0
    user.failed_attempts = (user.failed_attempts or 0) + 1
    if user.failed_attempts < MAX_FAILURES:
        return False
    user.locked_until, user.failed_attempts, user.first_failed_at = now + LOCK_DURATION, 0, None
    return True


def record_success(user: Lockable) -> None:
    user.failed_attempts, user.first_failed_at, user.locked_until = 0, None, None
