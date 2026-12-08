"""Background jobs (TRACK03 gap plan, Step 1).

Long work (open the bids and run Vendor trust + Bid leveling, re-run a comparison, parse uploaded files) is stored as a
`jobs` row and run outside the request, so a slow PDF never holds a request open long enough for a proxy to cut it.

Runner (env `JOBS_RUNNER`): `thread` (default; a small in-process pool), `celery` (when a Redis broker is set, the worker
runs `app.conductor.tasks.run_job`), `inline` (runs before the request returns; tests and one-off scripts).

Safety:
- a job is claimed with one conditional UPDATE (`queued` -> `running`), so two workers never run the same job;
- `Idempotency-Key` (or the same kind + target still queued/running) returns the existing job: a double-click is one job;
- on startup `recover()` puts jobs left `running` by a crash back to `queued` and runs them; each handler commits its
  work in one transaction at the end, so a job that died half-way left nothing behind and runs cleanly once.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_engine
from app.models import Job, now

log = logging.getLogger("pdesk.jobs")

Progress = Callable[[str, float], None]
Handler = Callable[[Session, Job, Progress], dict[str, Any]]
HANDLERS: dict[str, Handler] = {}
ACTIVE = ("queued", "running")
POOL_SIZE = int(os.getenv("JOBS_POOL_SIZE", "2"))
FAILED_MESSAGE = "This step failed. Please try again; if it fails again, contact your administrator."
_POOL: ThreadPoolExecutor | None = None
_LIVE: dict[str, dict[str, Any]] = {}    # job id -> latest {step, progress} while it runs in this process


_WRITERS = 0                               # jobs running now in this process (each holds the SQLite write lock to the end)
_WRITERS_LOCK = threading.Lock()


@contextmanager
def writing() -> Iterator[None]:
    """Marks a job as running. On SQLite the job's transaction holds the only write lock until it commits, so small
    best-effort writes (last seen, usage counters) are skipped or queued meanwhile instead of waiting and failing."""
    global _WRITERS
    with _WRITERS_LOCK:
        _WRITERS += 1
    try:
        yield
    finally:
        with _WRITERS_LOCK:
            _WRITERS -= 1


def writer_busy() -> bool:
    """True while a job in this process may hold the SQLite write lock (always False on PostgreSQL: row locks)."""
    return _WRITERS > 0 and get_engine().dialect.name == "sqlite"


class JobError(Exception):
    """Raised by a handler when the work cannot be done for a reason the user should read (shown as the job's error)."""


def handler(kind: str) -> Callable[[Handler], Handler]:
    """Register the function that does the work for one job kind."""
    def wrap(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn
    return wrap


def runner_mode() -> str:
    mode = os.getenv("JOBS_RUNNER", "").strip().lower()
    if mode in ("thread", "celery", "inline"):
        return mode
    return "celery" if os.getenv("CELERY_BROKER_URL") else "thread"


def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def inputs_dir(job_id: str) -> Path:
    """Where a job's uploaded bytes wait until the job runs (survives a restart; removed when the job ends)."""
    from app.config import get_settings
    return Path(get_settings().storage_dir) / "job_inputs" / job_id


def view(job: Job) -> dict[str, Any]:
    live = _LIVE.get(job.id, {}) if job.status == "running" else {}
    step, progress = live.get("step", job.step), float(live.get("progress", job.progress))
    return {"job_id": job.id, "kind": job.kind, "status": job.status, "step": step, "progress": round(progress, 3),
            "result": job.result, "result_ref": job.result_ref, "error": job.error, "project_id": job.project_id,
            "created_at": job.created_at, "updated_at": job.updated_at}


def find(db: Session, kind: str, project_id: str, target: str, key: str | None) -> Job | None:
    """The job already stored for this idempotency key, or still active for this kind + target."""
    return _existing(db, kind, project_id, target, key)


def _existing(db: Session, kind: str, project_id: str, target: str, key: str | None) -> Job | None:
    if key:
        return db.scalar(select(Job).where(Job.idempotency_key == key))
    return db.scalar(select(Job).where(Job.kind == kind, Job.project_id == project_id, Job.target == target,
                                       Job.status.in_(ACTIVE)).limit(1))


def submit(db: Session, *, kind: str, project_id: str, target: str, user_id: str | None, params: dict[str, Any] | None = None,
           key: str | None = None, job_id: str | None = None, runner: str | None = None) -> Job:
    """Store the job (or return the one already there for this key/target), commit, then start it."""
    if kind not in HANDLERS:
        raise KeyError(f"no handler for job kind {kind!r}")
    found = _existing(db, kind, project_id, target, key)
    if found is not None:
        return found
    job = Job(
        kind=kind, project_id=project_id, target=target, created_by=user_id, params=params or {}, idempotency_key=key,
        status="queued", progress=0.0, step="Waiting to start", attempts=0)
    if job_id:
        job.id = job_id
    db.add(job)
    try:
        db.commit()
    except IntegrityError:                  # the same key arrived twice at the same moment: return the winner
        db.rollback()
        winner = _existing(db, kind, project_id, target, key)
        if winner is None:
            raise
        return winner
    dispatch(job.id, runner)
    return job


def dispatch(job_id: str, runner: str | None = None) -> None:
    mode = runner or runner_mode()
    if mode == "none":                      # stored only (tests)
        return
    if mode == "inline":
        run_job(job_id)
    elif mode == "celery":
        from app.conductor.tasks import run_job_task
        run_job_task.delay(job_id)
    else:
        _pool().submit(run_job, job_id)


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=POOL_SIZE, thread_name_prefix="pdesk-job")
    return _POOL


def _claim(job_id: str) -> bool:
    with _factory()() as db:
        res = db.execute(update(Job).where(Job.id == job_id, Job.status == "queued")
                         .values(status="running", attempts=Job.attempts + 1, step="Starting", updated_at=now()))
        db.commit()
        return bool(getattr(res, "rowcount", 0))


def _progress_writer(job_id: str) -> Progress:
    """Live step + progress. Kept in memory for this process (SQLite: the job's own open transaction holds the write
    lock, so a second connection could only wait for it); also written to the row on databases with row locks
    (PostgreSQL), where a Celery worker in another process reports progress that way."""
    def write(step: str, frac: float) -> None:
        values = {"step": step[:120], "progress": max(0.0, min(0.99, frac))}
        _LIVE[job_id] = values
        if get_engine().dialect.name == "sqlite":
            return
        with _factory()() as db:
            db.execute(update(Job).where(Job.id == job_id).values(updated_at=now(), **values))
            db.commit()
    return write


def _finish(job_id: str, **values: Any) -> None:
    with _factory()() as db:
        db.execute(update(Job).where(Job.id == job_id).values(updated_at=now(), **values))
        db.commit()


def run_job(job_id: str) -> None:
    """Claim and run one job. Safe to call twice: only the caller that wins the claim does the work."""
    if not _claim(job_id):
        return
    try:
        with _factory()() as db:
            job = db.get(Job, job_id)
            if job is None:
                return
            fn = HANDLERS.get(job.kind)
            if fn is None:
                raise LookupError(f"no handler for job kind {job.kind!r}")
            with writing():
                result = fn(db, job, _progress_writer(job_id)) or {}
                db.commit()
        ref = result.pop("_ref", None) if isinstance(result, dict) else None
        _finish(job_id, status="done", progress=1.0, step="Done", result=result, result_ref=ref, error=None)
    except JobError as e:
        _finish(job_id, status="failed", step="Failed", error=str(e))
    except Exception:  # boundary: the UI gets a plain message; the cause goes to the log
        log.exception("job %s failed", job_id)
        _finish(job_id, status="failed", step="Failed", error=FAILED_MESSAGE)
    finally:
        _LIVE.pop(job_id, None)
        shutil.rmtree(inputs_dir(job_id), ignore_errors=True)


def recover(runner: str | None = None) -> int:
    """At startup: jobs a crash left `running` go back to `queued`; every queued job is started. Returns how many."""
    with _factory()() as db:
        db.execute(update(Job).where(Job.status == "running").values(status="queued", step="Resuming after a restart"))
        db.commit()
        ids = list(db.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at)))
    for jid in ids:
        dispatch(jid, runner)
    return len(ids)
