from __future__ import annotations

from typing import Any, TypeVar

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Item, Package, Project, User

_M = TypeVar("_M")


def get_or_404(db: Session, model: type[_M], key: Any, what: str) -> _M:
    """`db.get` for a row the caller needs: a missing row is a 404 with a plain message, never an AttributeError."""
    row = db.get(model, key)
    if row is None:
        raise HTTPException(404, f"{what} not found.")
    return row


def own_project(db: Session, user: User, pid: str) -> Project:
    """The project when the user is a member (W1 roles); 404 otherwise, 403 for a viewer's write request."""
    from app.auth import roles
    p = db.get(Project, pid)
    role = roles.project_role(db, user, p) if p is not None else None
    if p is None or role is None:
        raise HTTPException(404, "Project not found.")
    roles.enforce_view_only(user, role)
    return p


def own_package(db: Session, user: User, package_id: str) -> tuple[Project, Package]:
    pkg = db.get(Package, package_id)
    if pkg is None:
        raise HTTPException(404, "Package not found.")
    return own_project(db, user, pkg.project_id), pkg


def own_item(db: Session, user: User, item_id: str) -> tuple[Project, Item]:
    it = db.get(Item, item_id)
    if it is None:
        raise HTTPException(404, "Item not found.")
    return own_project(db, user, it.project_id), it


def package_by_code(db: Session, project: Project, code: str) -> Package:
    pkg = db.scalar(select(Package).where(Package.project_id == project.id, Package.code == code))
    if pkg is None:
        raise HTTPException(404, f"Package {code} not found.")
    return pkg


def item_by_code(db: Session, project: Project, code: str) -> Item:
    it = db.scalar(select(Item).where(Item.project_id == project.id, Item.code == code))
    if it is None:
        raise HTTPException(404, f"Item {code} not found.")
    return it


def paginate(rows: list[Any], response: Any, limit: int | None, cursor: str | None) -> list[Any]:
    """Opt-in cursor pagination for list endpoints (spec 15): with ?limit=N the body stays a JSON array (old clients unchanged)
    and the next page's opaque cursor is in the `X-Next-Cursor` header (absent on the last page)."""
    import base64
    if limit is None and cursor is None:
        return rows
    try:
        start = int(base64.urlsafe_b64decode(cursor.encode()).decode()) if cursor else 0
    except ValueError:  # binascii.Error, UnicodeError and int() failures are all ValueError
        raise HTTPException(422, "cursor is not valid.") from None
    n = max(1, min(limit or 50, 200))
    page = rows[start:start + n]
    if start + n < len(rows):
        response.headers["X-Next-Cursor"] = base64.urlsafe_b64encode(str(start + n).encode()).decode()
    response.headers["X-Total-Count"] = str(len(rows))
    return page
