"""One-time codes for "forgot password": 6 digits, valid for the current and previous 10-minute window.

Stateless: the code is an HMAC of the server secret, the email, the user's current password hash and the time window,
so it expires on its own and stops working the moment the password changes (single use). Wrong codes are counted by
the account lockout in the route, so the 1-in-a-million space cannot be brute-forced.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime

from app.config import get_settings

WINDOW_SECONDS = 600
CODE_DIGITS = 6
VALID_MINUTES = 10


def _window(now: datetime) -> int:
    return int(now.timestamp() // WINDOW_SECONDS)


def _code_for(email: str, password_hash: str, window: int) -> str:
    key = get_settings().session_secret.encode()
    msg = f"reset|{email}|{password_hash}|{window}".encode()
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return str(int.from_bytes(digest[:8], "big") % 10**CODE_DIGITS).zfill(CODE_DIGITS)


def make_code(email: str, password_hash: str, now: datetime) -> str:
    """The code to email now."""
    return _code_for(email, password_hash, _window(now))


def code_ok(email: str, password_hash: str, code: str, now: datetime) -> bool:
    """True when `code` matches this window or the previous one (so a code is good for 10 to 20 minutes)."""
    given = "".join(ch for ch in code if ch.isdigit())
    if len(given) != CODE_DIGITS:
        return False
    w = _window(now)
    return any(hmac.compare_digest(given, _code_for(email, password_hash, x)) for x in (w, w - 1))
