"""Step 1 (TRACK03 gap plan): long work runs as a background job.

`open-early`, `leveling/run`, `projects/{id}/files` and `packages/{id}/bids/upload` accept `?background=true` and answer
202 {job_id} at once; GET /jobs/{id} reports status, step and progress. A double-click (same Idempotency-Key, or the same
job already queued) never runs the work twice, and a job left `running` by a crash is re-queued and finished once."""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import jobs
from app.config import REPO_ROOT
from app.db import get_engine
from app.main import app
from app.models import Bid, Job

D = REPO_ROOT / "sample_docs"
WAIT_S = 60.0


def _session() -> Any:
    return sessionmaker(get_engine(), expire_on_commit=False)()


def _wait(c: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + WAIT_S
    while time.monotonic() < end:
        j = c.get(f"/api/v1/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} did not finish in {WAIT_S}s")


@pytest.fixture(scope="module")
def c() -> Iterator[TestClient]:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Jobs Tester", "email": "jobs@example.com"})
        yield client


@pytest.fixture(scope="module")
def pkg(c: TestClient) -> dict[str, Any]:
    p = c.post("/api/v1/projects", json={"name": "Jobs project", "site_city": "Chennai"}).json()
    pk = c.post(f"/api/v1/projects/{p['id']}/packages", json={"code": "SWG-J1", "title": "Switchgear"}).json()
    deadline = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    vendors = [{"name": "Vendor J (synthetic)", "email": "j@vendor-j.example"}]
    c.post(f"/api/v1/packages/{pk['id']}/invites", json={"deadline": deadline, "vendors": vendors})
    return {"project": p, "package": pk}


def test_bid_upload_in_background_returns_202_and_files_the_bid(c: TestClient, pkg: dict[str, Any]) -> None:
    # Arrange
    pid = pkg["package"]["id"]
    files = {"file": ("bid_a.pdf", (D / "bid_vendor_A.pdf").read_bytes(), "application/pdf")}
    # Act
    r = c.post(f"/api/v1/packages/{pid}/bids/upload?background=true", data={"vendor_name": "Vendor A Switchgear Pvt Ltd (synthetic)"}, files=files)
    # Assert
    assert r.status_code == 202, r.text
    j = _wait(c, r.json()["job_id"])
    assert j["status"] == "done" and j["kind"] == "bid_upload", j
    assert j["result"]["version"] == 1
    with _session() as db:
        assert db.scalar(select(Bid).where(Bid.package_id == pid, Bid.vendor_name == "Vendor A Switchgear Pvt Ltd (synthetic)")) is not None


def test_same_file_twice_is_one_job_and_one_bid(c: TestClient, pkg: dict[str, Any]) -> None:
    pid = pkg["package"]["id"]
    files = {"file": ("bid_b.pdf", (D / "bid_vendor_B.pdf").read_bytes(), "application/pdf")}
    form = {"vendor_name": "Vendor B Electricals (synthetic)"}
    first = c.post(f"/api/v1/packages/{pid}/bids/upload?background=true", data=form, files=files, headers={"Idempotency-Key": "dbl-click-1"})
    second = c.post(f"/api/v1/packages/{pid}/bids/upload?background=true", data=form, files=files, headers={"Idempotency-Key": "dbl-click-1"})
    assert first.json()["job_id"] == second.json()["job_id"]
    _wait(c, first.json()["job_id"])
    with _session() as db:
        assert len(list(db.scalars(select(Bid).where(Bid.package_id == pid, Bid.vendor_name == form["vendor_name"])))) == 1


def test_open_early_in_background_reports_steps_and_finishes(c: TestClient, pkg: dict[str, Any]) -> None:
    pid = pkg["package"]["id"]
    r = c.post(f"/api/v1/packages/{pid}/open-early?background=true", json={"reason": "Board meeting"})
    assert r.status_code == 202, r.text
    j = _wait(c, r.json()["job_id"])
    assert j["status"] == "done", j
    assert j["progress"] == 1.0 and j["step"]
    assert c.get(f"/api/v1/packages/{pid}/bids").json()["bids"][0]["status"] == "open"


def test_leveling_run_in_background_checks_the_seal_first(c: TestClient) -> None:
    p = c.post("/api/v1/projects", json={"name": "Sealed project", "site_city": "Pune"}).json()
    pk = c.post(f"/api/v1/projects/{p['id']}/packages", json={"code": "TX-J2", "title": "Transformer"}).json()
    r = c.post(f"/api/v1/packages/{pk['id']}/leveling/run?background=true")
    assert r.status_code == 409                      # refused at once, no job queued for work that cannot run


def test_project_files_in_background_returns_proposals(c: TestClient, pkg: dict[str, Any]) -> None:
    proj = pkg["project"]["id"]
    files = [("files", ("schedule.csv", (D / "schedule.csv").read_bytes(), "text/csv"))]
    r = c.post(f"/api/v1/projects/{proj}/files?background=true", files=files)
    assert r.status_code == 202, r.text
    j = _wait(c, r.json()["job_id"])
    assert j["status"] == "done", j
    assert j["result"]["uploaded"][0]["filename"] == "schedule.csv"


def test_another_user_cannot_read_the_job(c: TestClient, pkg: dict[str, Any]) -> None:
    files = [("files", ("log.csv", (D / "procurement_log.csv").read_bytes(), "text/csv"))]
    jid = c.post(f"/api/v1/projects/{pkg['project']['id']}/files?background=true", files=files).json()["job_id"]
    with TestClient(app) as other:
        other.post("/api/v1/identify", json={"name": "Other", "email": "other-jobs@example.com"})
        assert other.get(f"/api/v1/jobs/{jid}").status_code == 404
    _wait(c, jid)


def test_a_job_left_running_by_a_crash_is_finished_once_after_restart(pkg: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: a job the previous process claimed and never finished
    calls: list[str] = []
    monkeypatch.setitem(jobs.HANDLERS, "test_count", lambda db, job, progress: calls.append(job.id) or {"ok": True})
    with _session() as db:
        job = Job(project_id=pkg["project"]["id"], kind="test_count", target="t:1", status="running", created_by="x")
        db.add(job)
        db.commit()
        jid = job.id
    # Act: the new process starts; recovery runs twice (two workers starting together must not double-run it)
    jobs.recover(runner="inline")
    jobs.recover(runner="inline")
    # Assert
    with _session() as db:
        done = db.get(Job, jid)
        assert done is not None and done.status == "done" and done.result == {"ok": True}
    assert calls == [jid]


def test_an_active_job_for_the_same_target_is_reused(pkg: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(jobs.HANDLERS, "test_noop", lambda db, job, progress: {})
    with _session() as db:
        a = jobs.submit(db, kind="test_noop", project_id=pkg["project"]["id"], target="t:2", user_id="u", runner="none")
        b = jobs.submit(db, kind="test_noop", project_id=pkg["project"]["id"], target="t:2", user_id="u", runner="none")
        assert a.id == b.id


def test_a_failing_job_reports_a_plain_error(pkg: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(db: Any, job: Any, progress: Any) -> dict[str, Any]:
        raise RuntimeError("internal detail that must not leak")
    monkeypatch.setitem(jobs.HANDLERS, "test_boom", boom)
    with _session() as db:
        j = jobs.submit(db, kind="test_boom", project_id=pkg["project"]["id"], target="t:3", user_id="u", runner="inline")
        jid = j.id
    with _session() as db:
        failed = db.get(Job, jid)
        assert failed is not None and failed.status == "failed"
        assert failed.error and "internal detail" not in failed.error
