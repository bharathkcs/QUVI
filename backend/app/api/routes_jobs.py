"""Step 1: read a background job's status (the UI polls this every 1.5 s while a job runs)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import jobs
from app.api import job_handlers as _job_handlers  # noqa: F401  # registers the job kinds
from app.api.common import own_project
from app.db import get_session
from app.deps import current_user
from app.models import Job, User

router = APIRouter(prefix="/api/v1")
RECENT_JOBS = 20


@router.get("/jobs/{job_id}", response_model=None)
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    try:
        own_project(db, user, job.project_id)
    except HTTPException as e:
        raise HTTPException(404, "Job not found.") from e        # never reveal another project's job exists
    return jobs.view(job)


@router.get("/projects/{project_id}/jobs", response_model=None)
def project_jobs(project_id: str, active: bool = False, user: User = Depends(current_user),
                 db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """The project's latest jobs (newest first); `active=true` only queued/running, so a reloaded page can re-attach."""
    own_project(db, user, project_id)
    q = select(Job).where(Job.project_id == project_id)
    if active:
        q = q.where(Job.status.in_(jobs.ACTIVE))
    return [jobs.view(j) for j in db.scalars(q.order_by(Job.created_at.desc()).limit(RECENT_JOBS))]
