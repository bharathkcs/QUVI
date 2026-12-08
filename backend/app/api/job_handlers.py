"""Step 1: the four long requests as background jobs (queue_* store the job; the @jobs.handler functions do the work).

Uploaded bytes are written to `jobs.inputs_dir(job_id)` before the job is stored, so a restart can still finish it."""
from __future__ import annotations

import hashlib
import re
from typing import Any

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import jobs
from app.conductor import workflow
from app.models import Job, Package, Project, User, new_id

SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def accepted(job: Job) -> JSONResponse:
    return JSONResponse(status_code=202, content={"job_id": job.id, "status": job.status, "kind": job.kind})


def _key(user: User, key: str | None) -> str | None:
    """Scope a client's Idempotency-Key to the user, so two people can never collide on the same key."""
    return f"{user.id}:{key.strip()[:120]}" if key and key.strip() else None


def _save_inputs(job_id: str, blobs: list[tuple[str, bytes]]) -> list[dict[str, str]]:
    folder = jobs.inputs_dir(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for n, (name, data) in enumerate(blobs):
        path = folder / f"{n:03d}_{SAFE_NAME.sub('_', name)[-80:]}"
        path.write_bytes(data)
        out.append({"name": name, "path": str(path)})
    return out


def _load_inputs(job: Job) -> list[tuple[str, bytes]]:
    from pathlib import Path
    files = (job.params or {}).get("files") or []
    return [(f["name"], Path(f["path"]).read_bytes()) for f in files]


def _queue_with_files(db: Session, kind: str, proj: Project, target: str, user: User, blobs: list[tuple[str, bytes]],
                      params: dict[str, Any], key: str | None) -> Job:
    scoped = _key(user, key)
    found = jobs.find(db, kind, proj.id, target, scoped)
    if found is not None:
        return found
    job_id = new_id()
    params = {**params, "files": _save_inputs(job_id, blobs)}
    return jobs.submit(db, kind=kind, project_id=proj.id, target=target, user_id=user.id, params=params, key=scoped, job_id=job_id)


def queue_bid_upload(db: Session, proj: Project, pkg: Package, user: User, vendor: str, filename: str, data: bytes,
                     key: str | None) -> Job:
    digest = hashlib.sha256(data).hexdigest()[:16]
    target = f"package:{pkg.id}:bid:{digest}:{vendor[:60]}"
    return _queue_with_files(db, "bid_upload", proj, target, user, [(filename, data)],
                             {"package_id": pkg.id, "vendor_name": vendor}, key)


def queue_project_files(db: Session, proj: Project, user: User, blobs: list[tuple[str, bytes]], key: str | None) -> Job:
    digest = hashlib.sha256(b"".join(d for _, d in blobs)).hexdigest()[:16]
    return _queue_with_files(db, "project_files", proj, f"project:{proj.id}:files:{digest}", user, blobs, {}, key)


def queue_open_early(db: Session, proj: Project, pkg: Package, user: User, reason: str, key: str | None) -> Job:
    params = {"package_id": pkg.id, "reason": reason, "who": f"{user.name} <{user.email}>", "actor": user.email}
    return jobs.submit(db, kind="open_early", project_id=proj.id, target=f"package:{pkg.id}", user_id=user.id, params=params,
                       key=_key(user, key))


def queue_leveling(db: Session, proj: Project, pkg: Package, user: User, key: str | None) -> Job:
    return jobs.submit(db, kind="leveling_run", project_id=proj.id, target=f"package:{pkg.id}", user_id=user.id,
                       params={"package_id": pkg.id}, key=_key(user, key))


def _project_and_package(db: Session, job: Job) -> tuple[Project, Package]:
    pkg = db.get(Package, (job.params or {}).get("package_id"))
    proj = db.get(Project, job.project_id)
    if pkg is None or proj is None:
        raise jobs.JobError("The package was deleted before this step could run.")
    return proj, pkg


@jobs.handler("bid_upload")
def _run_bid_upload(db: Session, job: Job, progress: jobs.Progress) -> dict[str, Any]:
    from app.api.routes_packages import bid_out, store_uploaded_bid
    proj, pkg = _project_and_package(db, job)
    progress("Reading the bid", 0.2)
    (name, data), = _load_inputs(job)
    b = store_uploaded_bid(db, proj, pkg, (job.params or {})["vendor_name"], name, data)
    return {**bid_out(b), "_ref": f"bid:{b.id}"}


@jobs.handler("project_files")
def _run_project_files(db: Session, job: Job, progress: jobs.Progress) -> dict[str, Any]:
    from app.api.routes_core import ingest_files
    proj = db.get(Project, job.project_id)
    if proj is None:
        raise jobs.JobError("The project was deleted before the files could be read.")
    progress("Reading the files", 0.2)
    return ingest_files(db, proj, _load_inputs(job))


def _with_progress(progress: jobs.Progress) -> Any:
    return workflow.PROGRESS.set(progress)


@jobs.handler("open_early")
def _run_open_early(db: Session, job: Job, progress: jobs.Progress) -> dict[str, Any]:
    from app.api.routes_packages import open_package_early
    proj, pkg = _project_and_package(db, job)
    p = job.params or {}
    progress("Opening the bids", 0.1)
    token = _with_progress(progress)
    try:
        open_package_early(db, proj, pkg, p["who"], p["actor"], p["reason"])
    finally:
        workflow.PROGRESS.reset(token)
    run = workflow.latest_run(db, proj.id, "A3", f"package:{pkg.code}")
    return {"status": pkg.status, "opened_early_by": pkg.opened_early_by, "_ref": f"agent_run:{run.id}" if run else None}


@jobs.handler("leveling_run")
def _run_leveling(db: Session, job: Job, progress: jobs.Progress) -> dict[str, Any]:
    proj, pkg = _project_and_package(db, job)
    token = _with_progress(progress)
    try:
        run = workflow.run_a3(db, proj, pkg, trigger="user")
    finally:
        workflow.PROGRESS.reset(token)
    if run is None:
        raise jobs.JobError("At least two opened bids are needed to compare.")
    return {"status": "leveled", "_ref": f"agent_run:{run.id}"}
