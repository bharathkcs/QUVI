"""IMPROVEMENT_PLAN section 10 additions (additive, all under /api/v1):

- GET  /packages/{id}/answer               answer-first summary (F-01)
- GET  /packages/{id}/leveling/waterfall   quoted -> plugs -> tax -> leveled per vendor (F-02)
- GET  /docs/{id}/page/{n}.png?dpi=110     rendered page for the evidence viewer, cached on disk (F-03)
- GET  /items/{id}/clauses                 A4 clause matrix with coverage (F-04); /packages/{id}/clauses for every item
- GET  /proof                              web/public/proof.json (J-04)
- POST /demo/load?mode=recorded|live       seed the synthetic demo and say which mode is on (J-02, J-03)

No route here changes a decision; awards stay with the existing decision endpoints."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services
from app.api.common import own_item, own_package, own_project
from app.conductor import workflow
from app.config import REPO_ROOT, get_settings
from app.db import get_session
from app.deps import current_user
from app.models import Decision, Document, Item, User
from app.storage import storage
from app.trust.numbers import fmt_inr

router = APIRouter(prefix="/api/v1")
PROOF = REPO_ROOT / "web" / "public" / "proof.json"
DPI_MIN, DPI_MAX, DPI_DEFAULT = 50, 200, 110
# W13: SQLite has one writer and a demo load is one long write transaction (every agent runs). Many users loading at once
# then waited on the database lock and failed after its busy timeout; queue them here instead (PostgreSQL runs them in parallel).
_SQLITE_DEMO_LOCK = threading.Lock()
# After a queued demo load commits, keep the queue closed this long: SQLite's busy handler re-polls the write lock every
# <= 100 ms, so without a gap the next demo load took the lock first every time and a waiting login or usage write
# starved until its busy timeout (measured: 24 of 50 logins failed with "database is locked" in the load test).
SQLITE_DEMO_HANDOFF_S = 0.25


def _warm_ask_index(db: Session, project: Any) -> None:
    """Build the project's Ask-why index now, after the demo commit (W13). Otherwise the first question on every new demo
    project built it inside POST /ask: measured with 50 fresh demo projects, those builds (CPU plus a chunk write each)
    pushed the read p95 from ~0.2 s to several seconds for the first minute. A failure only means Ask builds it later."""
    try:
        services.project_index(db, project)
    except Exception:
        logging.getLogger("pdesk").exception("could not pre-build the Ask index for project %s", project.id)


@contextmanager
def _sqlite_demo_queue(db: Session) -> Iterator[None]:
    """One demo load at a time on SQLite (with a hand-off gap for other writers); no-op on PostgreSQL."""
    if db.get_bind().dialect.name != "sqlite":
        yield
        return
    with _SQLITE_DEMO_LOCK:
        try:
            yield
        finally:
            time.sleep(SQLITE_DEMO_HANDOFF_S)
DEMO_UPLOAD_MAX_MB = 10                       # J-03: one bid or datasheet; the general upload limit is MAX_UPLOAD_MB


def _a3(db: Session, user: User, package_id: str) -> tuple[Any, Any, dict[str, Any]]:
    proj, pkg = own_package(db, user, package_id)
    run = workflow.latest_run(db, proj.id, "A3", f"package:{pkg.code}")
    if run is None or not run.envelope:
        raise HTTPException(404, "No comparison yet. It runs when bids close.")
    return proj, pkg, run.envelope


# ------------------------------------------------------------------ F-01
@router.get("/packages/{package_id}/answer")
def answer(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    proj, pkg, env = _a3(db, user, package_id)
    res = env.get("result") or {}
    rec = res.get("recommended")
    ready = res.get("award_readiness") or {"status": "NOT_READY" if not rec else "READY_WITH_CONDITIONS",
                                           "blockers": [], "conditions": []}
    status = ready.get("status", "NOT_READY")
    can = bool(rec) and status != "NOT_READY"
    blockers, conds = list(ready.get("blockers") or []), list(ready.get("conditions") or [])
    vendors = res.get("vendors") or []
    checks = sum(1 for v in vendors if v.get("status", "comparable") == "comparable")
    if can and rec is not None:
        text = f"Yes, {rec['vendor']}, {fmt_inr(rec['leveled_total'])}."
    else:
        why = blockers[0] if blockers else (res.get("clarification_drafts") or ["No comparable bid yet."])[0]
        text = f"Not yet. {why}"
    dec = db.scalar(select(Decision).where(Decision.project_id == proj.id, Decision.decision_type == "award",
                                           Decision.subject["package_code"].as_string() == pkg.code)
                    .order_by(Decision.created_at.desc()).limit(1))
    return {"package_id": pkg.id, "package_code": pkg.code, "title": pkg.title, "can_award": can, "answer_text": text,
            "vendor": rec["vendor"] if rec else None, "leveled_total": rec["leveled_total"] if rec else None,
            "award_readiness": status, "comparable_vendors": checks, "conditions": conds, "blockers": blockers,
            "clarifications": len(res.get("clarification_drafts") or []),
            "primary_action": "award" if can else "send_clarification",
            "decision_id": dec.id if dec else None, "decision_status": dec.status if dec else None,
            "run_id": env.get("run_id"), "decided_by": "rules"}


# ------------------------------------------------------------------ F-02
@router.get("/packages/{package_id}/leveling/waterfall")
def waterfall(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    _, pkg, env = _a3(db, user, package_id)
    res = env.get("result") or {}
    out = []
    for v in res.get("vendors") or []:
        steps = v.get("waterfall") or [{"step": "quoted_total", "label": "Quoted total as printed", "amount": v.get("quoted_total"),
                                        "running_total": v.get("quoted_total"), "computed": False,
                                        "source_ids": [v["quoted_source_id"]] if v.get("quoted_source_id") else []}]
        out.append({"vendor": v["vendor"], "status": v.get("status", "comparable"), "quoted_total": v.get("quoted_total"),
                    "leveled_total": v.get("leveled_total"), "block_reasons": v.get("block_reasons") or [], "steps": steps})
    return {"package_code": pkg.code, "run_id": env.get("run_id"), "vendors": out, "sources": env.get("sources") or []}


# ------------------------------------------------------------------ F-03
@router.get("/docs/{doc_id}/page/{page}.png")
def page_image(doc_id: str, page: int, dpi: int = Query(DPI_DEFAULT), user: User = Depends(current_user),
               db: Session = Depends(get_session)) -> Response:
    import pymupdf
    d = db.get(Document, doc_id)
    if d is None or d.mime != "application/pdf":
        raise HTTPException(404, "Document not found.")
    own_project(db, user, d.project_id)
    dpi = max(DPI_MIN, min(DPI_MAX, int(dpi)))
    cache = get_settings().storage_dir / "page_cache"
    key = hashlib.sha256(f"{d.sha256}:{page}:{dpi}".encode()).hexdigest()
    hit = cache / f"{key}.png"
    if hit.is_file():
        return Response(hit.read_bytes(), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
    with pymupdf.open(storage().path(d.storage_key)) as doc:
        if not 1 <= page <= len(doc):
            raise HTTPException(404, "Page not found.")
        png = doc[page - 1].get_pixmap(dpi=dpi).tobytes("png")
    hit.parent.mkdir(parents=True, exist_ok=True)
    hit.write_bytes(png)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ------------------------------------------------------------------ F-04
def _clause_rows(env: dict[str, Any]) -> dict[str, Any]:
    res = env.get("result") or {}
    rows = [{"req_code": c.get("req_code"), "parameter": c.get("parameter"), "status": c.get("status") or c.get("verdict"),
             "mandatory": c.get("mandatory", True), "operator": c.get("operator"),
             "spec_value": c.get("spec_value"), "spec_unit": c.get("spec_unit"),
             "offered_value": c.get("offered_value", c.get("submittal_value")), "offered_unit": c.get("offered_unit", c.get("submittal_unit")),
             "basis": c.get("basis"), "reason": c.get("reason") or c.get("rule_applied"), "source_ids": c.get("source_ids") or [],
             "evidence": c.get("evidence")} for c in res.get("checks") or []]
    return {"overall": res.get("overall"), "coverage": res.get("coverage") or {"checked": 0, "total": len(rows), "not_assessed": 0},
            "status_counts": res.get("status_counts") or {}, "unreadable_pages": res.get("unreadable_pages") or [],
            "clauses": rows, "run_id": env.get("run_id"), "sources": env.get("sources") or []}


@router.get("/items/{item_id}/clauses")
def item_clauses(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    proj, it = own_item(db, user, item_id)
    run = workflow.latest_run(db, proj.id, "A4", f"item:{it.code}")
    if run is None or not run.envelope:
        raise HTTPException(404, "No submittal check yet for this item.")
    return {"item_code": it.code, **_clause_rows(run.envelope)}


@router.get("/packages/{package_id}/clauses")
def package_clauses(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    proj, pkg = own_package(db, user, package_id)
    out = []
    for it in db.scalars(select(Item).where(Item.package_id == pkg.id)):
        run = workflow.latest_run(db, proj.id, "A4", f"item:{it.code}")
        if run is not None and run.envelope:
            out.append({"item_code": it.code, **_clause_rows(run.envelope)})
    if not out:
        raise HTTPException(404, "No submittal check yet in this package.")
    return {"package_code": pkg.code, "items": out}


# ------------------------------------------------------------------ J-04
@router.get("/proof")
def proof() -> Any:
    if not PROOF.is_file():
        return {"status": "not_generated"}
    return json.loads(PROOF.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ J-02 / J-03
def _replay_state() -> dict[str, Any]:
    from app.llm.replay import run_info
    try:
        info = run_info()
    except ValueError:
        info = {}
    return {"available": bool(info.get("calls")), **{k: info.get(k) for k in ("replay_id", "calls", "note", "recorded_on")}}


def _mode_label(mode: str, use_replay: bool, llm_mode: str) -> str:
    if mode == "recorded":
        return "Recorded run (replayed, no AI key needed)" if use_replay else "No recorded run found: rules only, LLM off"
    return "Live: rules only, LLM off" if llm_mode == "off" else f"Live: model calls on ({llm_mode})"


def _warm_index_later(project_id: str) -> None:
    """After the response: build the Ask index for a copied demo project in its own session."""
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.models import Project
    with sessionmaker(get_engine(), expire_on_commit=False)() as s:
        p = s.get(Project, project_id)
        if p is not None:
            _warm_ask_index(s, p)


def _load_direct(db: Session, user: User, mode: str, progress: Any = None) -> dict[str, Any]:
    """Run every agent on the sample documents now (the original path; 7-20 s)."""
    from contextlib import nullcontext

    from app.llm import router as llm
    replay = _replay_state()
    use_replay = mode == "recorded" and replay["available"]
    with _sqlite_demo_queue(db), (llm.mode_override("replay") if use_replay else nullcontext()):  # per request; os.environ is never touched
        llm_mode = llm.mode()
        p = services.load_demo_project(db, user, progress=progress)
        db.commit()
        if progress:
            progress("Building the search index", 0.92)
        _warm_ask_index(db, p)
    return {"project_id": p.id, "mode": mode, "llm_mode": llm_mode, "mode_label": _mode_label(mode, use_replay, llm_mode),
            "replay": replay}


def _load_from_template(db: Session, user: User, mode: str) -> dict[str, Any]:
    """Copy the prebuilt sample project (about a second); see app/demo_template.py."""
    from app import demo_template
    ready = demo_template.ensure(mode)
    if ready is None:
        raise LookupError("no demo template")
    path, template_id = ready
    replay = _replay_state()
    use_replay = mode == "recorded" and replay["available"]
    llm_mode = demo_template._current_llm_mode(mode)
    with _sqlite_demo_queue(db):
        p = demo_template.clone(db, user, path, template_id)
        db.commit()
    return {"project_id": p.id, "mode": mode, "llm_mode": llm_mode, "mode_label": _mode_label(mode, use_replay, llm_mode),
            "replay": replay, "prepared": True}


@router.post("/demo/load")
def demo_load(tasks: BackgroundTasks, mode: Literal["recorded", "live"] = Query("live"), background: bool = Query(False),
              user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    """Recorded = the X-04 replay of the demo (no key, never calls out), copied from a template prebuilt at server
    start so it opens at once; falls back to running the pipeline directly. Live = the pipeline run now, rules only
    with the LLM off; with background=true it runs as a job (poll GET /demo/jobs/{id} for the progress bar)."""
    from app import demo_jobs, demo_template
    if mode == "live" and background:
        return demo_jobs.start(user, lambda s, u, prog: _load_direct(s, u, "live", prog))
    if mode == "recorded" and demo_template.enabled():
        try:
            out = _load_from_template(db, user, mode)
            tasks.add_task(_warm_index_later, out["project_id"])
            return out
        except Exception:  # boundary: the copy is an optimisation; fall back to the real pipeline (logged)
            logging.getLogger("pdesk.demo").exception("demo template copy failed; running the pipeline directly")
            db.rollback()
    return _load_direct(db, user, mode)


@router.get("/demo/jobs/{job_id}")
def demo_job(job_id: str, user: User = Depends(current_user)) -> Any:
    from app import demo_jobs
    out = demo_jobs.get(job_id, user)
    if out is None:
        raise HTTPException(404, "No such demo job.")
    return out


@router.post("/demo/upload")
async def demo_upload(project_id: str = Form(...), kind: Literal["bid", "datasheet"] = Form(...), file: UploadFile = File(...),
                      user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    """J-03 "Upload your own": a single bid (PDF or XLSX) or datasheet (PDF). Size-limited; the type is checked from the
    bytes (never the name or the browser's content type); the injection / hidden-text screen runs before anything is
    used, and flagged lines are returned so the user sees what was ignored."""
    p = own_project(db, user, project_id)
    limit = DEMO_UPLOAD_MAX_MB * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File too large: the limit for a single upload here is {DEMO_UPLOAD_MAX_MB} MB.")
    is_pdf, is_zip = data[:5] == b"%PDF-", data[:4] == b"PK"
    if not (is_pdf or (is_zip and kind == "bid")):
        raise HTTPException(415, "Only PDF (bids, datasheets) or XLSX (bids) files are accepted.")
    name = (file.filename or "upload").replace("/", "_").replace("\\", "_")[-120:]
    doc = services.ingest_document(db, p, kind, name, data, vendor_name=None)
    db.commit()
    sus = doc.suspicious_content or []
    return {"document_id": doc.id, "filename": doc.filename, "kind": doc.kind, "pages": doc.pages, "flagged": len(sus),
            "suspicious": [{"page": x.get("page"), "line": x.get("line"), "reason": x.get("reason"), "text": (x.get("text") or "")[:200],
                            "bbox": x.get("bbox")}
                           for x in sus]}
