"""Password / PIN hashing with the standard library only (hashlib.scrypt) and the password policy.

Stored format: ``scrypt$<n>$<r>$<p>$<salt b64>$<key b64>``. Verification recomputes with the stored parameters
(bounded, so a tampered row cannot make a login burn unbounded memory) and compares in constant time.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os

SCHEME = "scrypt"
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32
MAX_N = 2 ** 16                       # refuse stored params above this (memory guard)
MAX_R = 16
MAX_P = 4
SCRYPT_MAXMEM = 64 * 1024 * 1024
MAX_PASSWORD_LENGTH = 128
_FIELDS = 6


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=KEY_BYTES, maxmem=SCRYPT_MAXMEM)


def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"{SCHEME}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(key)}"


def _parse(stored: str) -> tuple[int, int, int, bytes, bytes] | None:
    parts = stored.split("$")
    if len(parts) != _FIELDS or parts[0] != SCHEME:
        return None
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, key = base64.b64decode(parts[4], validate=True), base64.b64decode(parts[5], validate=True)
    except (ValueError, binascii.Error):
        return None
    if not (1 < n <= MAX_N and n & (n - 1) == 0 and 0 < r <= MAX_R and 0 < p <= MAX_P and salt and key):
        return None
    return n, r, p, salt, key


def verify_password(password: str, stored: str | None) -> bool:
    """True only when `stored` is a well-formed scrypt hash of `password`."""
    if not stored or not password:
        return False
    parsed = _parse(stored)
    if parsed is None:
        return False
    n, r, p, salt, key = parsed
    return hmac.compare_digest(_derive(password, salt, n, r, p), key)


def password_problem(password: str, min_length: int) -> str | None:
    """A friendly sentence when the password/PIN is not acceptable, else None."""
    if len(password) < min_length:
        return f"Please use at least {min_length} characters (a 4-digit PIN is fine)." if min_length == 4 \
            else f"Please use at least {min_length} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Please use at most {MAX_PASSWORD_LENGTH} characters."
    return None
