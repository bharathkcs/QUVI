"""W1 simple login (ADR 0008): one screen, email + password or 4-digit PIN; a new email creates the account.

POST /auth/login, POST /auth/logout (+ old aliases), POST /auth/change-password, GET /auth/session (who is signed in, or null).
POST /auth/forgot-password emails a 6-digit code; POST /auth/reset-password checks it, sets the new password and signs in.
Project members (invite by email with a role) live in `routes_members`. Passwords are never logged, stored in clear, or returned.
"""

from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analytics import client_ip, record_sign_in, truncate_ip
from app.auth import guest, hashing, limits, lockout, reset_code, roles
from app.auth.clock import Clock, get_clock
from app.auth.session import METHOD_PASSWORD, clear_session_cookie, set_session_cookie
from app.config import get_settings
from app.db import get_session
from app.deps import BLOCKED_MESSAGE, current_user, optional_user
from app.models import User
from app.notify.service import send_email

router = APIRouter()  # included by routes_core under /api/v1
log = logging.getLogger("app.auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
MAX_EMAIL_LENGTH = 254
MIN_NAME_LENGTH = 2
MAX_NAME_LENGTH = 80
WRONG_PASSWORD = "That password or PIN is not right for this email."
ADMIN_SEED_MESSAGE = "This account must be set up by an administrator."
WRONG_OLD_PASSWORD = "Your current password or PIN is not right."
LOCKED = "Too many wrong tries. Please wait {minutes} minutes and try again."
TOO_MANY = "Too many sign-in attempts from this network. Please wait a minute."
NO_ACCOUNT = "No account uses this email yet. Choose Create account instead."
ACCOUNT_EXISTS = "An account with this email already exists. Sign in, or use Forgot password."
BAD_CODE = "That code is not right or has expired. Request a new one."


class LoginIn(BaseModel):
    email: str = Field(max_length=MAX_EMAIL_LENGTH)
    password: str = Field(max_length=hashing.MAX_PASSWORD_LENGTH + 1)
    name: str | None = Field(default=None, max_length=MAX_NAME_LENGTH)  # optional; used only when the email is new
    # "signin": the account must exist; "signup": the email must be new; "auto" (old clients): a new email creates it.
    mode: Literal["auto", "signin", "signup"] = "auto"


class ForgotIn(BaseModel):
    email: str = Field(max_length=MAX_EMAIL_LENGTH)


class ResetIn(BaseModel):
    email: str = Field(max_length=MAX_EMAIL_LENGTH)
    code: str = Field(max_length=12)
    new_password: str = Field(max_length=hashing.MAX_PASSWORD_LENGTH + 1)


class ChangePasswordIn(BaseModel):
    old_password: str = Field(default="", max_length=hashing.MAX_PASSWORD_LENGTH + 1)
    new_password: str = Field(max_length=hashing.MAX_PASSWORD_LENGTH + 1)


def user_out(u: User) -> dict[str, object]:
    """Public view of a user. Never includes the password hash or lockout state."""
    admin_view = roles.is_admin_viewer(u.email)
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "theme": u.theme,
        "language": u.language,
        "phone": u.phone,
        "notify_channels": u.notify_channels,
        "is_admin": roles.is_admin(u.email) or admin_view,
        "admin_read_only": admin_view and not roles.is_admin(u.email),
        "has_password": bool(u.password_hash),
        "guest": guest.is_guest(u),
    }


def normalise_email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Please enter a valid email address.")
    return email


def name_from_email(email: str) -> str:
    """Name is optional at login (asked later in Settings); start with the email's local part."""
    local = re.sub(r"[._\-+]+", " ", email.split("@", 1)[0]).strip().title()[:MAX_NAME_LENGTH]
    return local if len(local) >= MIN_NAME_LENGTH else "New user"


def check_password_policy(password: str) -> None:
    problem = hashing.password_problem(password, get_settings().auth_min_password_length)
    if problem:
        raise HTTPException(422, problem)


def _too_many(message: str, retry_after: int) -> JSONResponse:
    return JSONResponse(
        {"type": "rate_limited", "title": message, "status": 429, "retry_after": retry_after},
        status_code=429,
        media_type="application/problem+json",
        headers={"Retry-After": str(retry_after)},
    )


def _locked(retry_after: int) -> JSONResponse:
    minutes = max(1, -(-retry_after // 60))
    return _too_many(LOCKED.format(minutes=minutes), retry_after)


def _set_password(user: User, password: str, clock: Clock) -> None:
    user.password_hash, user.password_set_at = hashing.hash_password(password), clock()


def display_name(raw: str | None, email: str) -> str:
    """The name the person typed (trimmed, control characters removed) when it is long enough, else one from the email."""
    name = "".join(ch if ch.isprintable() else " " for ch in (raw or "")).strip()[:MAX_NAME_LENGTH]
    return name if len(name) >= MIN_NAME_LENGTH else name_from_email(email)


def _register(db: Session, email: str, password: str, clock: Clock, name: str | None = None) -> User | None:
    """Create the account for a new email. None when another request created it first (then verify normally)."""
    user = User(name=display_name(name, email), email=email)
    _set_password(user, password, clock)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    log.info("account created", extra={"user_id": user.id})
    return user


def _verify_existing(db: Session, user: User, password: str, request: Request, clock: Clock) -> JSONResponse | None:
    """Check the password of an existing account; an error response, or None when it matches (or is being claimed)."""
    blocked = user.status == "blocked"
    now = clock()
    wait = lockout.retry_after_seconds(user, now)
    if wait is not None:
        return _locked(wait)
    if blocked and user.password_hash is None:  # never claimable; do not reveal the state either
        raise HTTPException(401, WRONG_PASSWORD)
    if user.password_hash is None:  # older account, or reset by an admin: this login sets it
        _set_password(user, password, clock)
        user.session_epoch += 1  # sessions from before the claim end
        log.info("password set on first login", extra={"user_id": user.id})
    elif not hashing.verify_password(password, user.password_hash):
        locked_now = lockout.record_failure(user, now)
        db.commit()
        log.warning("login failed", extra={"user_id": user.id, "ip": truncate_ip(client_ip(request)), "locked": locked_now})
        if locked_now:
            return _locked(int(lockout.LOCK_DURATION.total_seconds()))
        raise HTTPException(401, WRONG_PASSWORD)
    if blocked:  # only someone who knows the password learns the account is paused
        db.commit()
        raise HTTPException(403, BLOCKED_MESSAGE)
    lockout.record_success(user)
    db.commit()
    return None


def _admin_claim_refused(email: str) -> bool:
    """True when `email` is an admin address whose account may not be created or claimed through the login screen."""
    if get_settings().admin_claim_open:
        return False
    refused = roles.is_admin(email) or roles.is_admin_viewer(email)
    if refused:
        log.warning("admin-email self-claim refused", extra={"email_hash": hash(email) & 0xFFFF})
    return refused


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_session), clock: Clock = Depends(get_clock)) -> object:
    ok, retry = limits.login_allowed(client_ip(request), clock())
    if not ok:
        return _too_many(TOO_MANY, retry)
    email = normalise_email(body.email)
    if guest.is_guest_email(email):
        raise HTTPException(403, guest.GUEST_EMAIL_MESSAGE)
    user = db.scalar(select(User).where(User.email == email).with_for_update())  # row lock: concurrent guesses are counted
    if (user is None or user.password_hash is None) and _admin_claim_refused(email):
        raise HTTPException(403, ADMIN_SEED_MESSAGE)
    if body.mode == "signin" and (user is None or user.password_hash is None):
        raise HTTPException(404, NO_ACCOUNT)
    if body.mode == "signup" and user is not None and user.password_hash is not None:
        raise HTTPException(409, ACCOUNT_EXISTS)
    if user is None or user.password_hash is None:
        check_password_policy(body.password)  # new or unclaimed account: the password being set must qualify
    elif len(body.password) > hashing.MAX_PASSWORD_LENGTH:
        raise HTTPException(422, hashing.password_problem(body.password, 0))
    created = False
    if user is None:
        user = _register(db, email, body.password, clock, body.name)
        created = user is not None
        user = user or db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(409, "Please try again.")
    if not created:
        problem = _verify_existing(db, user, body.password, request, clock)
        if problem is not None:
            return problem
    set_session_cookie(response, request, user.id, user.session_epoch, METHOD_PASSWORD)
    record_sign_in(db, request, user.id, "signup" if created else "password")
    return {**user_out(user), "created": created}


def _build_shared_sample(db: Session, host: User) -> str:
    """Load the sample project for the demo host: the instant template copy, else the full pipeline (rules only)."""
    from app.api import routes_proof

    try:
        return str(routes_proof._load_from_template(db, host, "recorded")["project_id"])
    except Exception:  # boundary: the template is an optimisation; fall back to the real pipeline (logged)
        log.exception("guest demo: template copy failed; running the sample pipeline")
        db.rollback()
        return str(routes_proof._load_direct(db, host, "recorded")["project_id"])


@router.post("/auth/guest")
def guest_start(request: Request, response: Response, db: Session = Depends(get_session)) -> object:
    """"Try the sample project, no sign-up": a 24-hour read-only guest session on the shared sample project."""
    from app import ratelimit

    ok, retry = guest.start_allowed(ratelimit.token_key(client_ip(request)))
    if not ok:
        return _too_many("Too many demo sessions from this network. Please wait and try again.", retry)
    project = guest.ensure_shared_project(db, _build_shared_sample)
    visitor = guest.create_guest(db, project)
    set_session_cookie(response, request, visitor.id, visitor.session_epoch, METHOD_PASSWORD)
    record_sign_in(db, request, visitor.id, "guest")
    log.info("guest demo started", extra={"user_id": visitor.id, "project_id": project.id})
    return {**user_out(visitor), "project_id": project.id}


@router.get("/auth/session")
def session_state(user: User | None = Depends(optional_user)) -> dict[str, object]:
    """Who is signed in, without an error when nobody is: the UI asks this on first load, so the login screen does not
    start with a failed request in the browser console. Returns the same user shape as GET /me, or null."""
    return {"signed_in": user is not None, "user": user_out(user) if user is not None else None}


@router.post("/auth/logout")
@router.post("/logout")
@router.post("/identity/switch")
def logout(request: Request, response: Response, user: User | None = Depends(optional_user), db: Session = Depends(get_session)) -> dict[str, bool]:
    if user is not None:
        user.session_epoch += 1  # a copied cookie stops working too
        db.commit()
    clear_session_cookie(response, request)
    return {"ok": True}


@router.post("/auth/change-password")
def change_password(
    body: ChangePasswordIn,
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> object:
    check_password_policy(body.new_password)
    wait = lockout.retry_after_seconds(user, clock())
    if wait is not None:
        return _locked(wait)
    if user.password_hash is not None and not hashing.verify_password(body.old_password, user.password_hash):
        lockout.record_failure(user, clock())
        db.commit()
        log.warning("change-password failed", extra={"user_id": user.id, "ip": truncate_ip(client_ip(request))})
        raise HTTPException(403, WRONG_OLD_PASSWORD)
    _set_password(user, body.new_password, clock)
    lockout.record_success(user)
    user.session_epoch += 1  # every other session ends; this browser gets a fresh cookie
    db.commit()
    log.info("password changed", extra={"user_id": user.id})
    set_session_cookie(response, request, user.id, user.session_epoch, METHOD_PASSWORD)
    return {"ok": True}


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_session), clock: Clock = Depends(get_clock)) -> object:
    """Emails a 6-digit code when the account exists. The answer is the same either way, so it never reveals who has an account."""
    ok, retry = limits.login_allowed(client_ip(request), clock())
    if not ok:
        return _too_many(TOO_MANY, retry)
    email = normalise_email(body.email)
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and user.password_hash is not None:
        code = reset_code.make_code(email, user.password_hash, clock())
        send_email(email, "Your QUVI password reset code",
                   f"Your code is {code}. It is valid for {reset_code.VALID_MINUTES} minutes.\n"
                   "If you did not ask to reset your password, ignore this email.\n\n"
                   "QUVI · Quality · Unified · Vendor · Intelligence\nAI-powered procurement & supply-chain intelligence")
        log.info("password reset code sent", extra={"user_id": user.id})
    return {"ok": True, "valid_minutes": reset_code.VALID_MINUTES}


@router.post("/auth/reset-password")
def reset_password(
    body: ResetIn, request: Request, response: Response, db: Session = Depends(get_session), clock: Clock = Depends(get_clock)
) -> object:
    """Checks the emailed code, sets the new password, ends every other session and signs this browser in."""
    ok, retry = limits.login_allowed(client_ip(request), clock())
    if not ok:
        return _too_many(TOO_MANY, retry)
    check_password_policy(body.new_password)
    email = normalise_email(body.email)
    if guest.is_guest_email(email):
        raise HTTPException(403, guest.GUEST_EMAIL_MESSAGE)
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is None or user.password_hash is None:
        raise HTTPException(400, BAD_CODE)
    wait = lockout.retry_after_seconds(user, clock())
    if wait is not None:
        return _locked(wait)
    if not reset_code.code_ok(email, user.password_hash, body.code, clock()):
        lockout.record_failure(user, clock())
        db.commit()
        log.warning("password reset code rejected", extra={"user_id": user.id, "ip": truncate_ip(client_ip(request))})
        raise HTTPException(400, BAD_CODE)
    _set_password(user, body.new_password, clock)
    lockout.record_success(user)
    user.session_epoch += 1
    db.commit()
    log.info("password reset", extra={"user_id": user.id})
    set_session_cookie(response, request, user.id, user.session_epoch, METHOD_PASSWORD)
    record_sign_in(db, request, user.id, "reset")
    return user_out(user)
