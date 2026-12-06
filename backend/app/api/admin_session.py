"""Admin console access (spec 22.1, 22.2): the secret-URL token state, the signed pd_admin cookie, session records
and the admin / writer dependencies."""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from fastapi import Cookie, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.analytics import client_ip, parse_ua, truncate_ip
from app.auth import roles
from app.config import REPO_ROOT, get_settings
from app.deps import optional_user
from app.models import AdminAccess, User, now

NOT_FOUND_HTML = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Not found</title></head><body><h1>Page not found</h1></body></html>"
)


ADMIN_COOKIE = "pd_admin"


class _State:
    """Token hashes live only in the running process (22.1). Rotation replaces them."""

    def __init__(self) -> None:
        full = os.getenv("ADMIN_URL_TOKEN") or secrets.token_urlsafe(32)
        if not os.getenv("ADMIN_URL_TOKEN"):
            path = REPO_ROOT / "data" / "admin_url.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                full = path.read_text().strip().rsplit("/", 1)[-1]
            else:
                path.write_text(f"/{os.getenv('ADMIN_PATH_PREFIX', 'console')}/{full}\n")  # shown once to the operator
        self.full_hash = hashlib.sha256(full.encode()).hexdigest()
        view = os.getenv("ADMIN_VIEW_TOKEN")
        self.view_hash = hashlib.sha256(view.encode()).hexdigest() if view else None
        self.generation = 0  # bump to end all admin sessions
        self.fails: dict[str, list[float]] = defaultdict(list)


STATE = _State()


PREFIX = os.getenv("ADMIN_PATH_PREFIX", "console")


MAX_FAILS = int(os.getenv("ADMIN_MAX_FAILED_ATTEMPTS", "10"))


SESSION_H = int(os.getenv("ADMIN_SESSION_HOURS", "12"))


SEC_HEADERS = {"Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex", "Cache-Control": "no-store"}


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="pd_admin")


def not_found() -> HTMLResponse:
    """Byte-identical to the product's 404 page (AC-AD-01)."""
    return HTMLResponse(NOT_FOUND_HTML, status_code=404)


def _log_access(db: Session, request: Request, outcome: str) -> None:
    ua = parse_ua(request.headers.get("user-agent", ""))
    db.add(AdminAccess(path_redacted=f"/{PREFIX}/***", outcome=outcome, ip_trunc=truncate_ip(client_ip(request)), os=ua["os"], browser=ua["browser"]))
    db.commit()


def _record_admin_session(db: Session, request: Request, name: str | None, read_only: bool) -> None:
    """admin_sessions row (22.2): who opened the console, from where, on what device. Best effort."""
    try:
        from app.analytics import geo, parse_ua
        from app.models import AdminSession

        ip = client_ip(request)
        ua, g = parse_ua(request.headers.get("user-agent", "")), geo(ip)
        db.add(
            AdminSession(
                actor_name=name,
                ip_trunc=truncate_ip(ip),
                city=g.get("city"),
                country=g.get("country"),
                os=ua["os"],
                browser=ua["browser"],
                device_type=ua["device"],
                read_only=read_only,
                expires_at=now() + timedelta(hours=SESSION_H),
            )
        )
        db.commit()
    except SQLAlchemyError:  # best effort: the console still opens; the failure is logged, not shown
        logging.getLogger("admin").warning("could not record the admin session", exc_info=True)
        db.rollback()


def _console_page() -> HTMLResponse:
    """The console is the Next.js page web/out/admin/index.html (hash routed; data comes from /api/v1/admin)."""
    page = Path(os.getenv("WEB_OUT", str(REPO_ROOT / "web" / "out"))) / "admin" / "index.html"
    if not page.exists():
        return HTMLResponse(
            "<!doctype html><title>Console</title><p>The console is not built. Run `make web-build`.</p>", status_code=503, headers=SEC_HEADERS
        )
    return HTMLResponse(page.read_text(encoding="utf-8"), headers=SEC_HEADERS)


class Admin(BaseModel):
    read_only: bool
    name: str | None


def _admin_from_user(user: User | None) -> Admin | None:
    if user is None:
        return None
    if roles.is_admin(user.email):
        return Admin(read_only=False, name=user.email)
    if roles.is_admin_viewer(user.email):
        return Admin(read_only=True, name=user.email)
    return None


def admin(pd_admin: str | None = Cookie(default=None), user: User | None = Depends(optional_user)) -> Admin:
    """W1: a signed-in user with the admin flag (ADMIN_EMAILS). The old secret-URL cookie only when AUTH_REQUIRED=false."""
    found = _admin_from_user(user)
    if found is not None:
        return found
    if get_settings().auth_required or not pd_admin:
        raise HTTPException(404, "Not found")
    try:
        d = _signer().loads(pd_admin, max_age=SESSION_H * 3600)
    except BadSignature:
        raise HTTPException(404, "Not found") from None
    if d.get("gen") != STATE.generation:
        raise HTTPException(404, "Not found")
    return Admin(read_only=d["ro"], name=d.get("name"))


def writer(a: Admin = Depends(admin)) -> Admin:
    if a.read_only:
        raise HTTPException(403, "This console session is read-only.")  # AC-AD-09
    return a


def _actor(a: Admin, request: Request) -> str:
    return f"{a.name or 'admin (no name)'} @ {truncate_ip(client_ip(request))}"


