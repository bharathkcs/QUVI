"""Project roles (owner / approver / viewer) and the admin flag (ADMIN_EMAILS plus admins added in the console).

- owner: the project's creator; everything, including members and deleting the project.
- approver: works on the project and may confirm awards.
- viewer: read-only (may still ask questions and run what-if previews, which change nothing).
"""
from __future__ import annotations

from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Project, ProjectMember, User

OWNER = "owner"
APPROVER = "approver"
VIEWER = "viewer"
ROLES = (OWNER, APPROVER, VIEWER)
INVITABLE_ROLES = (APPROVER, VIEWER)
AWARD_ROLES = frozenset({OWNER, APPROVER})
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
VIEWER_READ_ONLY_POSTS = ("/ask", "/what-if")          # POSTs that only compute an answer
VIEW_ONLY_MESSAGE = "You have view-only access to this project. Ask its owner for the approver role."
_WRITE_MARK = "_pd_write_request"


def _emails(raw: str) -> frozenset[str]:
    return frozenset(e.strip().lower() for e in raw.split(",") if e.strip())


def console_admins(level: str) -> frozenset[str]:
    """Admin emails added in the admin console (`admins.full` / `admins.view`), on top of ADMIN_EMAILS."""
    from app import runtime_config

    value = runtime_config.get(None, f"admins.{level}") or []
    return frozenset(str(e).strip().lower() for e in value if str(e).strip())


def is_admin(email: str) -> bool:
    e = email.lower()
    return e in _emails(get_settings().admin_emails) or e in console_admins("full")


def is_admin_viewer(email: str) -> bool:
    e = email.lower()
    return e in _emails(get_settings().admin_view_emails) or e in console_admins("view")


def project_role(db: Session, user: User, project: Project) -> str | None:
    """The user's role on the project, or None when they are not a member."""
    if project.created_by == user.id:
        return OWNER
    member = db.get(ProjectMember, (project.id, user.id))
    return member.role if member is not None and member.role in ROLES else None


def require_role(db: Session, user: User, project: Project, allowed: Iterable[str], message: str) -> str:
    """403 with `message` unless the user's role is in `allowed` (404 when not a member at all)."""
    role = project_role(db, user, project)
    if role is None:
        raise HTTPException(404, "Project not found.")
    if role not in frozenset(allowed):
        raise HTTPException(403, message)
    return role


def mark_request(user: User, method: str, path: str) -> None:
    """Remember on the request's user object whether this request changes data (read by `own_project`)."""
    is_write = method.upper() in WRITE_METHODS and not path.rstrip("/").endswith(VIEWER_READ_ONLY_POSTS)
    setattr(user, _WRITE_MARK, is_write)


def is_write_request(user: User) -> bool:
    return bool(getattr(user, _WRITE_MARK, False))


def enforce_view_only(user: User, role: str) -> None:
    if role == VIEWER and is_write_request(user):
        raise HTTPException(403, VIEW_ONLY_MESSAGE)
