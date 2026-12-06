"""HANDOFF 2.B: "Run live" as a background job with a progress bar instead of a request that blocks for 7-20 s.

POST /demo/load?mode=live&background=true starts the real pipeline in a worker thread and returns a job id at once;
GET /demo/jobs/{id} reports the stage in plain words, a 0..1 progress value and the elapsed time. Jobs live in memory
(one process); a job belongs to the user who started it and is forgotten an hour after it ends."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.db import get_engine
from app.models import User, new_id

log = logging.getLogger("pdesk.demo")
JOB_TTL_S = 3600
RUNNING_CAP = 0.95            # the bar never claims "done" before the work is
AGENT_STAGE_EXPECTED_S = 12.0  # typical length of the agent stage, used only to move the bar smoothly inside it


@dataclass
class DemoJob:
    job_id: str
    user_id: str
    status: str = "running"
    stage: str = "Starting"
    progress: float = 0.02
    started: float = field(default_factory=time.monotonic)
    stage_started: float = field(default_factory=time.monotonic)
    ended: float | None = None
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def view(self) -> dict[str, Any]:
        progress = self.progress
        if self.status == "running" and self.stage == "Running the agents":  # smooth inside the long stage
            frac = min(1.0, (time.monotonic() - self.stage_started) / AGENT_STAGE_EXPECTED_S)
            progress = min(RUNNING_CAP, self.progress + (0.9 - self.progress) * frac)
        end = self.ended or time.monotonic()
        out = {"job_id": self.job_id, "status": self.status, "stage": self.stage, "progress": round(progress, 3),
               "elapsed_s": round(end - self.started, 1), **self.result}
        if self.error:
            out["error"] = self.error
        return out


_JOBS: dict[str, DemoJob] = {}
_LOCK = threading.Lock()


def _forget_old() -> None:
    cutoff = time.monotonic() - JOB_TTL_S
    with _LOCK:
        for jid in [j for j, job in _JOBS.items() if job.ended and job.ended < cutoff]:
            del _JOBS[jid]


def get(job_id: str, user: User) -> dict[str, Any] | None:
    job = _JOBS.get(job_id)
    return job.view() if job is not None and job.user_id == user.id else None


def start(user: User, work: Callable[[Any, User, Callable[[str, float], None]], dict[str, Any]]) -> dict[str, Any]:
    """Run `work(db, user, progress)` in a thread with its own session; `work` commits and returns the result fields."""
    _forget_old()
    job = DemoJob(job_id=new_id(), user_id=user.id)
    with _LOCK:
        _JOBS[job.job_id] = job

    def progress(stage: str, frac: float) -> None:
        job.stage, job.progress, job.stage_started = stage, max(job.progress, frac), time.monotonic()

    def run() -> None:
        try:
            with sessionmaker(get_engine(), expire_on_commit=False)() as db:
                me = db.get(User, user.id)
                if me is None:
                    raise LookupError("the user who started this job no longer exists")
                job.result = work(db, me, progress)
            job.status, job.stage, job.progress = "done", "Ready", 1.0
        except Exception:  # boundary: the job reports failure to the UI; the cause goes to the log
            log.exception("demo job %s failed", job.job_id)
            job.status, job.error = "failed", "Setting up the demo failed. Please try again."
        finally:
            job.ended = time.monotonic()

    threading.Thread(target=run, name=f"demo-job-{job.job_id[:8]}", daemon=True).start()
    return {"job_id": job.job_id, "status": "running"}


def snapshot() -> list[dict[str, Any]]:
    """For tests and the admin view: every job as plain data."""
    return [asdict(j) for j in _JOBS.values()]
