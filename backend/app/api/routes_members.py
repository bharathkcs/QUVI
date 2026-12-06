"""W1 project members: the owner invites people by email as approver or viewer (Settings); members are listed for all."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.api.routes_auth import MAX_EMAIL_LENGTH, normalise_email
from app.auth import roles
from app.db import get_session
from app.deps import current_user
from app.models import Project, ProjectMember, User

router = APIRouter()                       # included by routes_core under /api/v1
log = logging.getLogger("app.auth")
OWNER_ONLY = "Only the project owner can change who has access."
OWNER_IS_FIXED = "The project owner always keeps the owner role."
NO_ACCOUNT = "No one has signed in with that email yet. Ask them to sign in once, then invite them."


class MemberIn(BaseModel):
    email: str = Field(max_length=MAX_EMAIL_LENGTH)
    role: str = Field(max_length=20)                     # checked after the project access check (no 422 before 404)


def _member_out(user: User, role: str) -> dict[str, str]:
    return {"user_id": user.id, "email": user.email, "name": user.name, "role": role}


def _owner_project(db: Session, user: User, project_id: str) -> Project:
    p = own_project(db, user, project_id)
    roles.require_role(db, user, p, {roles.OWNER}, OWNER_ONLY)
    return p


@router.get("/projects/{project_id}/members")
def list_members(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, str]]:
    p = own_project(db, user, project_id)
    owner = db.get(User, p.created_by)
    out = [_member_out(owner, roles.OWNER)] if owner is not None else []
    rows = db.scalars(select(ProjectMember).where(ProjectMember.project_id == p.id, ProjectMember.user_id != p.created_by))
    for m in rows:
        member = db.get(User, m.user_id)
        if member is not None and member.status != "deleted":
            out.append(_member_out(member, m.role))
    return out


@router.post("/projects/{project_id}/members")
def invite_member(project_id: str, body: MemberIn, user: User = Depends(current_user),
                  db: Session = Depends(get_session)) -> dict[str, str]:
    p = _owner_project(db, user, project_id)
    if body.role not in roles.INVITABLE_ROLES:
        raise HTTPException(422, "Role must be approver or viewer.")
    email = normalise_email(body.email)
    invitee = db.scalar(select(User).where(User.email == email))
    # Only existing accounts: a placeholder account would be claimed by whoever signs in with that email first.
    if invitee is None or invitee.status == "deleted" or not invitee.password_hash:
        raise HTTPException(404, NO_ACCOUNT)
    if invitee.id == p.created_by:
        raise HTTPException(409, OWNER_IS_FIXED)
    member = db.get(ProjectMember, (p.id, invitee.id))
    if member is None:
        db.add(ProjectMember(project_id=p.id, user_id=invitee.id, role=body.role))
    else:
        member.role = body.role
    db.commit()
    log.info("member set", extra={"user_id": user.id, "project_id": p.id, "role": body.role})
    return _member_out(invitee, body.role)


@router.delete("/projects/{project_id}/members/{member_id}")
def remove_member(project_id: str, member_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_session)) -> dict[str, str]:
    p = _owner_project(db, user, project_id)
    if member_id == p.created_by:
        raise HTTPException(409, OWNER_IS_FIXED)
    member = db.get(ProjectMember, (p.id, member_id))
    if member is None:
        raise HTTPException(404, "That person is not a member of this project.")
    db.delete(member)
    db.commit()
    log.info("member removed", extra={"user_id": user.id, "project_id": p.id})
    return {"removed": member_id}
