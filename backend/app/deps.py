"""Who is calling (W1, ADR 0008): signed HTTP-only session cookie set by POST /api/v1/auth/login.

The cookie carries the user's session epoch, so a password change or an admin block / sign-out / reset ends it.
With AUTH_REQUIRED=true only password-login sessions count; the dev-only /identify cookies are refused.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Cookie, Depends, HTTPException, Request
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import jobs
from app.auth import guest, roles
from app.auth.session import COOKIE, MAX_AGE, METHOD_PASSWORD, read_session, sign_session, signer
from app.config import get_settings
from app.db import get_session
from app.models import User, now

log = logging.getLogger("pdesk.auth")

__all__ = ["COOKIE", "MAX_AGE", "current_user", "optional_user", "sign_uid", "user_from_cookie"]
SIGN_IN_MESSAGE = "Please sign in with your email and password."
INVALID_MESSAGE = "Your session is not valid. Please sign in again."
BLOCKED_MESSAGE = "Access paused, contact your administrator."
LAST_SEEN_RESOLUTION = timedelta(seconds=60)


def _signer() -> URLSafeTimedSerializer:
    """Kept for callers that only need the user id from the cookie (analytics)."""
    return signer()


def sign_uid(uid: str, epoch: int = 0) -> str:
    return sign_session(uid, epoch)


def user_from_cookie(token: str | None, db: Session) -> User | None:
    """The active user behind a session cookie, or None (blocked users raise 403)."""
    claims = read_session(token) if token else None
    if claims is None:
        return None
    if get_settings().auth_required and claims.method != METHOD_PASSWORD:
        return None
    user = db.get(User, claims.user_id)
    if user is None or user.status == "deleted" or str(user.session_epoch) != claims.epoch:
        return None
    if user.status == "blocked":
        raise HTTPException(403, BLOCKED_MESSAGE)
    return user


def _last_seen_stale(last: datetime | None, at: datetime) -> bool:
    """True when `users.last_seen_at` is older than LAST_SEEN_RESOLUTION. Writing it on every request turned each read
    into a write (on SQLite, a wait for the single write lock behind any long transaction); minute precision is all the
    admin "active users" views need (W13)."""
    if last is None:
        return True
    return _utc_naive(at) - _utc_naive(last) >= LAST_SEEN_RESOLUTION


def _utc_naive(d: datetime) -> datetime:
    """SQLite hands back naive UTC datetimes, PostgreSQL aware ones: compare both as naive UTC."""
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo is not None else d


def _stamp_last_seen(db: Session, user: User, stamp: datetime) -> None:
    """Best effort: a busy database (a long job holding the SQLite write lock) must never fail the page."""
    try:
        user.last_seen_at = stamp
        db.commit()
    except OperationalError:
        db.rollback()
        log.warning("last-seen not saved: database busy")


def current_user(request: Request, pd_uid: str | None = Cookie(default=None), db: Session = Depends(get_session)) -> User:
    if not pd_uid:
        raise HTTPException(401, SIGN_IN_MESSAGE)
    user = user_from_cookie(pd_uid, db)
    if user is None:
        raise HTTPException(401, INVALID_MESSAGE)
    stamp = now()
    if _last_seen_stale(user.last_seen_at, stamp) and not jobs.writer_busy():
        _stamp_last_seen(db, user, stamp)
    roles.mark_request(user, request.method, request.url.path)
    guest.enforce(user, request)   # demo guests: read-only, 24 h, capped questions
    return user


def optional_user(pd_uid: str | None = Cookie(default=None), db: Session = Depends(get_session)) -> User | None:
    """Like current_user but returns None instead of 401 (used by the admin console gate)."""
    try:
        return user_from_cookie(pd_uid, db)
    except HTTPException:
        return None
