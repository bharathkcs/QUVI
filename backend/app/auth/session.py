"""Signed session cookie: HttpOnly, SameSite=Lax, Secure over https (COOKIE_SECURE=auto).

Payload ``<user id>:<session epoch>:<method>``. Bumping the user's epoch (password change, admin block, admin
sign-out, admin password reset) ends every session. `method` is "pw" for a password login and "dev" for the
test-only /identify route; with AUTH_REQUIRED=true only "pw" sessions are accepted.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.config import get_settings

COOKIE = "pd_uid"
MAX_AGE = 30 * 24 * 3600
METHOD_PASSWORD = "pw"
METHOD_DEV = "dev"


@dataclass(frozen=True)
class SessionClaims:
    user_id: str
    epoch: str
    method: str


def signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="pd_uid")


def sign_session(user_id: str, epoch: int = 0, method: str = METHOD_DEV) -> str:
    return signer().dumps(f"{user_id}:{epoch}:{method}")


def read_session(token: str) -> SessionClaims | None:
    try:
        raw = signer().loads(token, max_age=MAX_AGE)
    except BadSignature:
        return None
    if not isinstance(raw, str):
        return None
    user_id, _, rest = raw.partition(":")
    epoch, _, method = rest.partition(":")
    return SessionClaims(user_id=user_id, epoch=epoch or "0", method=method or METHOD_DEV)


def cookie_is_secure(request: Request) -> bool:
    mode = get_settings().cookie_secure.strip().lower()
    if mode in ("true", "1", "yes"):
        return True
    if mode in ("false", "0", "no"):
        return False
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def set_session_cookie(response: Response, request: Request, user_id: str, epoch: int, method: str) -> None:
    response.set_cookie(COOKIE, sign_session(user_id, epoch, method), max_age=MAX_AGE, httponly=True, samesite="lax",
                        secure=cookie_is_secure(request), path="/")


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=cookie_is_secure(request))
