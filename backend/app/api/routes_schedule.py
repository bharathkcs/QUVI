"""A7-03 / F-05: project critical path (CPM + joint Monte Carlo) over `schedule_links`."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.conductor import workflow
from app.db import get_session
from app.deps import current_user
from app.models import User

router = APIRouter(prefix="/api/v1")


@router.get("/projects/{project_id}/critical-path", response_model=None)
def critical_path(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    try:
        return workflow.critical_path(db, p)
    except ValueError as e:                      # a cycle in the schedule links
        raise HTTPException(422, str(e)) from e
