"""Admin console "Admins": who may open the console, and adding or removing admins without touching the environment.

- Admins from the server settings (ADMIN_EMAILS / ADMIN_VIEW_EMAILS) are listed but cannot be removed here, so the
  console can never lock everyone out.
- Only a person who already has a QUVI account can be made an admin (they sign up first). An unclaimed admin address
  could otherwise be taken by whoever registers it first, since sign-up does not verify email ownership.
- You cannot remove yourself. Every change is saved through runtime_config (audited, takes effect within seconds).
Imported at the end of routes_admin."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.api.admin_session import Admin, _actor, admin, writer
from app.api.routes_admin import api
from app.auth.roles import _emails
from app.config import get_settings
from app.db import get_session
from app.models import User

LEVELS = ("full", "view")


class AdminIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    level: Literal["full", "view"] = "full"


def _console_list(db: Session, level: str) -> list[str]:
    return [str(e).strip().lower() for e in (runtime_config.get(db, f"admins.{level}") or []) if str(e).strip()]


def _server_list(level: str) -> frozenset[str]:
    s = get_settings()
    return _emails(s.admin_emails if level == "full" else s.admin_view_emails)


def _row(db: Session, email: str, level: str, source: str, me: str | None) -> dict[str, Any]:
    u = db.scalar(select(User).where(func.lower(User.email) == email))
    return {"email": email, "level": level, "source": source, "name": u.name if u else None, "has_account": u is not None,
            "last_seen_at": u.last_seen_at if u else None, "you": email == (me or "").lower()}


@api.get("/admins", response_model=None)
def list_admins(a: Admin = Depends(admin), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for level in LEVELS:
        for email in sorted(_server_list(level)):
            out.append(_row(db, email, level, "server", a.name))
            seen.add(email)
        for email in _console_list(db, level):
            if email not in seen:
                out.append(_row(db, email, level, "console", a.name))
                seen.add(email)
    return out


def _set(db: Session, request: Request, a: Admin, level: str, emails: list[str], reason: str) -> None:
    runtime_config.set_value(db, f"admins.{level}", emails, _actor(a, request), reason=reason)
    db.commit()


@api.post("/admins", response_model=None)
def add_admin(body: AdminIn, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "Enter an email address.")
    if email in _server_list("full") or email in _server_list("view"):
        raise HTTPException(409, "This email is already an admin from the server settings.")
    if db.scalar(select(func.count()).select_from(User).where(func.lower(User.email) == email)) == 0:
        raise HTTPException(422, "No QUVI account uses this email yet. Ask them to sign up first, then add them here.")
    other = "view" if body.level == "full" else "full"
    if email in _console_list(db, other):          # moving between full and view-only
        _set(db, request, a, other, [e for e in _console_list(db, other) if e != email], f"admin {email} changed level")
    current = _console_list(db, body.level)
    if email not in current:
        _set(db, request, a, body.level, [*current, email], f"admin {email} added")
    return {"email": email, "level": body.level}


@api.delete("/admins/{email}", response_model=None)
def remove_admin(email: str, request: Request, a: Admin = Depends(writer), db: Session = Depends(get_session)) -> dict[str, str]:
    email = email.strip().lower()
    if email == (a.name or "").lower():
        raise HTTPException(409, "You cannot remove yourself. Ask another admin to do it.")
    if email in _server_list("full") or email in _server_list("view"):
        raise HTTPException(409, "This admin comes from the server settings and cannot be removed here.")
    for level in LEVELS:
        current = _console_list(db, level)
        if email in current:
            _set(db, request, a, level, [e for e in current if e != email], f"admin {email} removed")
            return {"email": email, "status": "removed"}
    raise HTTPException(404, "That email is not an admin.")
