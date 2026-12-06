"""Per-IP rate limit for the login endpoint (reuses the shared fixed-window limiter, Redis-backed when configured)."""
from __future__ import annotations

from datetime import datetime

from app import ratelimit

LOGIN_PER_IP_PER_MINUTE = 20
WINDOW_SECONDS = 60


def login_allowed(ip: str, now: datetime) -> tuple[bool, int]:
    """Count one login attempt from `ip` (only a short hash of it is used as the key). Returns (allowed, retry seconds)."""
    return ratelimit.hit(f"login:{ratelimit.token_key(ip)}", LOGIN_PER_IP_PER_MINUTE, WINDOW_SECONDS, now=now.timestamp())
