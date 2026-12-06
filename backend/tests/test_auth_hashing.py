"""W1: password hashing (stdlib scrypt), password policy and brute-force lockout units."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.auth import hashing, lockout

T0 = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)


def test_hash_is_scrypt_with_unique_salts() -> None:
    a, b = hashing.hash_password("1234"), hashing.hash_password("1234")
    assert a.startswith("scrypt$16384$8$1$") and b.startswith("scrypt$16384$8$1$")
    assert a != b                                                 # 16-byte random salt per hash
    assert a.split("$")[4] != b.split("$")[4]
    assert "1234" not in a


def test_verify_accepts_right_and_rejects_wrong_password() -> None:
    stored = hashing.hash_password("correct horse")
    assert hashing.verify_password("correct horse", stored)
    assert not hashing.verify_password("correct horsE", stored)
    assert not hashing.verify_password("", stored)


@pytest.mark.parametrize("stored", [None, "", "plain", "scrypt$1$2", "md5$1$2$3$aa$bb", "scrypt$x$8$1$aa$bb",
                                    "scrypt$1048576$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA"])
def test_verify_is_false_for_missing_malformed_or_oversized_hashes(stored: str | None) -> None:
    assert hashing.verify_password("1234", stored) is False


@pytest.mark.parametrize("pw,ok", [("123", False), ("1234", True), ("correct horse", True), ("x" * 129, False)])
def test_password_policy_uses_configured_minimum(pw: str, ok: bool) -> None:
    assert (hashing.password_problem(pw, min_length=4) is None) is ok


def test_password_policy_minimum_is_configurable() -> None:
    assert hashing.password_problem("12345", min_length=8) is not None
    assert hashing.password_problem("12345678", min_length=8) is None


def _user() -> SimpleNamespace:
    return SimpleNamespace(failed_attempts=0, first_failed_at=None, locked_until=None)


def test_five_failures_inside_the_window_lock_for_fifteen_minutes() -> None:
    u = _user()
    for i in range(lockout.MAX_FAILURES - 1):
        assert lockout.record_failure(u, T0 + timedelta(minutes=i)) is False
    assert lockout.record_failure(u, T0 + timedelta(minutes=5)) is True
    assert lockout.retry_after_seconds(u, T0 + timedelta(minutes=5)) == 15 * 60
    assert lockout.retry_after_seconds(u, T0 + timedelta(minutes=19, seconds=59)) == 1
    assert lockout.retry_after_seconds(u, T0 + timedelta(minutes=20)) is None


def test_failures_spread_beyond_the_window_do_not_lock() -> None:
    u = _user()
    for i in range(10):
        assert lockout.record_failure(u, T0 + timedelta(minutes=16 * i)) is False
    assert lockout.retry_after_seconds(u, T0 + timedelta(minutes=200)) is None


def test_success_clears_the_counter() -> None:
    u = _user()
    for i in range(4):
        lockout.record_failure(u, T0 + timedelta(seconds=i))
    lockout.record_success(u)
    assert u.failed_attempts == 0 and u.first_failed_at is None and u.locked_until is None
    assert lockout.record_failure(u, T0 + timedelta(seconds=10)) is False


def test_naive_database_datetimes_are_treated_as_utc() -> None:
    u = _user()
    u.locked_until = (T0 + timedelta(minutes=1)).replace(tzinfo=None)      # SQLite drops the tz
    assert lockout.retry_after_seconds(u, T0) == 60
