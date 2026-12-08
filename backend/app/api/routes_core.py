"""Identity, projects (UJ-01, UJ-02), packages, items list, documents, export."""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date
from typing import Any

import numpy as np
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config, services
from app.api import routes_auth, routes_members
from app.api.common import get_or_404, own_item, own_package, own_project, paginate
from app.api.routes_auth import user_out
from app.auth import roles
from app.auth.session import METHOD_DEV, set_session_cookie
from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.ml.train import load_model, match_features
from app.models import AgentRun, Alert, Bid, Decision, Document, Item, Package, PassportEvent, Project, ProjectMember, User, Vendor
from app.storage import storage

router = APIRouter(prefix="/api/v1")
router.include_router(routes_auth.router)     # W1: /auth/login, /auth/logout, /auth/change-password
router.include_router(routes_members.router)  # W1: /projects/{id}/members
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


class StartIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)                 # AC-01.1
    email: str


@router.post("/identify", response_model=None)
@router.post("/identity/start", response_model=None)
def identify(body: StartIn, request: Request, response: Response, db: Session = Depends(get_session)) -> dict[str, Any]:
    """Dev/test-only sign-in by email (no password). Closed (404) whenever AUTH_REQUIRED=true (W1)."""
    if get_settings().auth_required:
        raise HTTPException(404, "Not found")
    email = body.email.strip().lower()                              # BR-01
    if not _EMAIL.match(email):
        raise HTTPException(422, "Please enter a valid email address.")
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(name=body.name.strip(), email=email)
        db.add(user)
        db.commit()
    if user.status == "blocked":                                   # UJ-AD-07: blocked emails cannot enter
        raise HTTPException(403, "Access paused, contact your administrator.")
    set_session_cookie(response, request, user.id, user.session_epoch, METHOD_DEV)
    return user_out(user)


@router.get("/me", response_model=None)
def me(user: User = Depends(current_user)) -> dict[str, Any]:
    return user_out(user)


class MeIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    theme: str | None = Field(default=None, pattern="^(light|dark|system)$")
    language: str | None = None
    phone: str | None = None
    notify_channels: list[str] | None = None


@router.patch("/me", response_model=None)
def patch_me(body: MeIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(user, k, v)
    db.commit()
    return user_out(user)


@router.get("/public/welcome", response_model=None)
def welcome(db: Session = Depends(get_session)) -> dict[str, bytearray]:
    """AC-01.4: one-line usage notice with link to the privacy notice."""
    return {"notice": runtime_config.get(db, "content.welcome_notice"), "privacy_url": runtime_config.get(db, "content.privacy_url")}


# ------------------------------------------------------------------ projects
class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    site_city: str | None = None
    currency: str = "INR"
    timezone: str = "Asia/Kolkata"


def proj_out(p: Project, db: Session | None = None, role: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"role": role} if role else {}
    out |= {"id": p.id, "name": p.name, "site_city": p.site_city, "currency": p.currency, "timezone": p.timezone, "is_demo": p.is_demo}
    if db is not None:
        out["counts"] = {
            "packages": db.scalar(select(func.count()).select_from(Package).where(Package.project_id == p.id)),
            "items": db.scalar(select(func.count()).select_from(Item).where(Item.project_id == p.id)),
            "documents": db.scalar(select(func.count()).select_from(Document).where(Document.project_id == p.id)),
            "open_alerts": db.scalar(select(func.count()).select_from(Alert).where(Alert.project_id == p.id, Alert.status == "open")),
            "pending_decisions": db.scalar(
                select(func.count()).select_from(Decision).where(Decision.project_id == p.id, Decision.status == "pending")
            ),
        }
    return out


@router.post("/projects", response_model=None)
def create_project(body: ProjectIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = Project(**body.model_dump(), created_by=user.id)
    db.add(p)
    db.flush()
    from app.persist import ensure_owner

    ensure_owner(db, p)  # project_members: the creator is the owner
    db.commit()
    return proj_out(p)


@router.get("/projects", response_model=None)
def list_projects(
    response: Response,
    limit: int | None = None,
    cursor: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> list[Any]:
    member_of = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
    mine = db.scalars(select(Project).where((Project.created_by == user.id) | Project.id.in_(member_of)))
    return paginate([proj_out(p, db, roles.project_role(db, user, p)) for p in mine], response, limit, cursor)


@router.get("/projects/{project_id}", response_model=None)
def get_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    return proj_out(own_project(db, user, project_id), db)


@router.post("/projects/demo", response_model=None)
def demo(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = services.load_demo_project(db, user)
    db.commit()
    return proj_out(p, db)


@router.delete("/projects/{project_id}", response_model=None)
def delete_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str]:
    p = own_project(db, user, project_id)
    roles.require_role(db, user, p, {roles.OWNER}, "Only the project owner can delete it.")
    from app.models import AskMessage, AskSession, ChunkRow, Clarification, EmailMessage, Invite, ProjectMember, VendorCheck

    pk_ids = [k.id for k in db.scalars(select(Package).where(Package.project_id == p.id))]
    vendor_ids = [v.id for v in db.scalars(select(Vendor).where(Vendor.project_id == p.id))]
    for model, cond in [
        (VendorCheck, VendorCheck.vendor_id.in_(vendor_ids)),
        (Vendor, Vendor.project_id == p.id),
        (Clarification, Clarification.package_id.in_(pk_ids)),
        (Bid, Bid.package_id.in_(pk_ids)),
        (Invite, Invite.package_id.in_(pk_ids)),
        (PassportEvent, PassportEvent.project_id == p.id),
        (AgentRun, AgentRun.project_id == p.id),
        (Alert, Alert.project_id == p.id),
        (Decision, Decision.project_id == p.id),
        (AskMessage, AskMessage.project_id == p.id),
        (AskSession, AskSession.project_id == p.id),
        (EmailMessage, EmailMessage.project_id == p.id),
        (ChunkRow, ChunkRow.project_id == p.id),
        (Document, Document.project_id == p.id),
        (Item, Item.project_id == p.id),
        (Package, Package.project_id == p.id),
        (ProjectMember, ProjectMember.project_id == p.id),
    ]:
        for row in db.scalars(select(model).where(cond)):
            db.delete(row)
        db.flush()
    db.delete(p)
    db.commit()
    return {"deleted": project_id}


@router.get("/projects/{project_id}/export", response_model=None)
def export_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> StreamingResponse:
    p = own_project(db, user, project_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(proj_out(p, db), default=str, indent=2))
        z.writestr(
            "items.json",
            json.dumps(
                [{c.name: getattr(i, c.name) for c in Item.__table__.columns} for i in db.scalars(select(Item).where(Item.project_id == p.id))],
                default=str,
                indent=2,
            ),
        )
        z.writestr(
            "agent_runs.json",
            json.dumps([r.envelope for r in db.scalars(select(AgentRun).where(AgentRun.project_id == p.id))], default=str, indent=2),
        )
        z.writestr(
            "passport.json",
            json.dumps(
                [
                    {"item_id": e.item_id, "agent": e.agent, "event": e.event_type, "summary": e.summary, "at": e.created_at}
                    for e in db.scalars(select(PassportEvent).where(PassportEvent.project_id == p.id))
                ],
                default=str,
                indent=2,
            ),
        )
        for d in db.scalars(select(Document).where(Document.project_id == p.id)):
            z.writestr(f"documents/{d.kind}/{d.filename}", storage().get(d.storage_key))
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="project_{p.id[:8]}.zip"'})


# ------------------------------------------------------------------ files + proposals (UJ-02)
_PROPOSALS: dict[str, dict[str, Any]] = {}


def _spec_proposal(doc: Document, name: str) -> dict[str, Any] | None:
    """A package proposal from a specification's 'Section N - title' and 'Package:' lines; a spec without them (a city bid
    packet, a utility RFP) is proposed from the equipment named near its top (`spec_guess`), with a code prefix that
    `ingest_files` numbers. None when neither is found."""
    from app.agents.a1_intake.spec_guess import guess_package
    parsed = services.load_parsed(doc)
    lines = parsed.clean_lines()
    title = next((l for l in lines[:3] if re.match(r"^section\s+\d", l.text, re.I)), None)
    pk = next((re.search(r"Package:\s*([A-Z0-9-]+)", l.text) for l in lines[:5] if "Package:" in l.text), None)
    if title is None:
        g = guess_package([l.text for l in lines])
        if g is None:
            return None
        ln = lines[g["line_index"]]
        return {"prefix": g["prefix"], "category": g["category"], "title": g["title"], "document_id": doc.id,
                "source": {"document_id": doc.id, "filename": name, "page": ln.page, "line": ln.n}}
    known = guess_package([title.text])
    return {
        "code": pk.group(1) if pk else re.sub(r"\D", "", title.text)[:6],
        "title": title.text.split(" - ", 1)[-1],
        "category": known["category"] if known else None,
        "document_id": doc.id,
        "source": {"document_id": doc.id, "filename": name, "page": title.page, "line": title.n},
    }


def _upload_out(doc: Document, name: str) -> dict[str, Any]:
    """One uploaded file as the client sees it, with OCR and not-recognised warnings."""
    meta = doc.meta or {}
    warns = [x["message"] for x in meta.get("ocr_low_confidence_pages", [])]
    if doc.kind == "other":
        warns.append(f"{name}: not recognised as a schedule or a procurement log; it was kept but not read.")
    return {
        "id": doc.id,
        "filename": doc.filename,
        "kind": doc.kind,
        "suspicious_content": doc.suspicious_content or [],
        "ocr_pages": meta.get("ocr_pages", []),
        "ocr_low_confidence_pages": meta.get("ocr_low_confidence_pages", []),
        "warnings": warns,
    }


def _propose_items(prop: dict[str, Any], sched_rows: list[Any], log_rows: list[Any]) -> None:
    """Item proposals from schedule rows, then the record linker joins procurement-log rows by code and asks when names disagree."""
    model, _ = load_model("item_matcher")
    for r in sched_rows:
        prop["items"].append(
            {
                "code": r.get("item_code"),
                "name": r.get("activity_name"),
                "required_on_site": r.get("required_on_site") or None,
                "total_float_days": r.get("total_float_days"),
                "source": {"file": r["_file"], "row": r["_row"]},
                "tick": True,
            }
        )
    for r in log_rows:  # record linker: schedule vs log names
        hit = next((i for i in prop["items"] if i["code"] == r.get("item_code")), None)
        if hit is None:
            prop["items"].append(
                {
                    "code": r.get("item_code"),
                    "name": r.get("item_name"),
                    "required_on_site": None,
                    "source": {"file": r["_file"], "row": r["_row"]},
                    "tick": True,
                    "log": r,
                }
            )
            continue
        hit["log"] = r
        if model is not None and hit.get("name") and r.get("item_name"):
            pr = float(model.predict_proba(np.array([match_features(hit["name"], r["item_name"])]))[0][1])
            if pr < 0.80:
                prop["questions"].append(
                    {"question": f"Is '{hit['name']}' the same as '{r['item_name']}'?", "item_code": hit["code"], "confidence": round(pr, 2)}
                )


def _ingest_batch(db: Session, p: Any, blobs: list[tuple[str, bytes]]) -> tuple[list[dict[str, Any]], list[Any], list[Any], list[Any]]:
    """Parse and index every uploaded file (CPU-heavy: text, OCR, chunks). Runs in a worker thread, not on the event loop."""
    out: list[dict[str, Any]] = []
    sched_rows: list[Any] = []
    log_rows: list[Any] = []
    specs: list[Any] = []
    for name, data in blobs:
        if name.lower().endswith(".csv"):
            rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig", "replace"))))
            kind = "schedule" if rows and "required_on_site" in rows[0] else "procurement_log" if rows and "item_code" in rows[0] else "other"
            doc = services.ingest_document(db, p, kind, name, data)
            (sched_rows if kind == "schedule" else log_rows if kind == "procurement_log" else []).extend(
                [dict(r, _row=i + 2, _file=name) for i, r in enumerate(rows)]
            )
        else:
            doc = services.ingest_document(db, p, "spec", name, data)
            spec = _spec_proposal(doc, name)
            if spec is not None:
                specs.append(spec)
        out.append(_upload_out(doc, name))
    return out, sched_rows, log_rows, specs


def ingest_files(db: Session, p: Any, blobs: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Parse every file, add spec / schedule / log proposals for the project and return them (caller commits)."""
    from app.agents.a1_intake.spec_guess import next_code
    out, sched_rows, log_rows, specs = _ingest_batch(db, p, blobs)
    prop = _PROPOSALS.setdefault(p.id, {"packages": [], "items": [], "questions": []})
    taken = set(db.scalars(select(Package.code).where(Package.project_id == p.id))) | {k["code"] for k in prop["packages"]}
    for s in specs:
        code = s.get("code") or next_code(s["prefix"], taken)
        taken.add(code)
        prop["packages"].append({"code": code, "title": s["title"], "category": s.get("category"),
                                 "spec_document_id": s["document_id"], "source": s["source"], "tick": True})
    _propose_items(prop, sched_rows, log_rows)
    return {"uploaded": out, "proposals": prop}


@router.post("/projects/{project_id}/files", response_model=None)
async def upload_files(project_id: str, files: list[UploadFile] = File(...), background: bool = Query(False),
                       idempotency_key: str | None = Header(None), user: User = Depends(current_user),
                       db: Session = Depends(get_session)) -> dict[str, Any] | JSONResponse:
    """Upload specs, schedules and procurement logs. `?background=true`: 202 {job_id}; parsing runs as a job (Step 1)."""
    p = own_project(db, user, project_id)
    blobs = [(f.filename or "upload", await f.read()) for f in files]
    if background:
        from app.api import job_handlers
        return job_handlers.accepted(await run_in_threadpool(job_handlers.queue_project_files, db, p, user, blobs, idempotency_key))
    result = await run_in_threadpool(ingest_files, db, p, blobs)
    db.commit()
    return result


@router.get("/projects/{project_id}/proposals", response_model=None)
def proposals(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    own_project(db, user, project_id)
    return _PROPOSALS.get(project_id, {"packages": [], "items": [], "questions": []})


class ConfirmIn(BaseModel):
    package_codes: list[str] | None = None
    item_codes: list[str] | None = None


def _update_item(it: Item, row: dict[str, Any], lg: dict[str, Any]) -> None:
    """Newer dates and log values from a re-uploaded schedule / procurement log; blank cells keep what is there."""
    if row.get("required_on_site"):
        it.required_on_site = date.fromisoformat(row["required_on_site"])
    if row.get("total_float_days"):
        it.total_float_days = int(row["total_float_days"])
    if lg.get("quoted_lead_time_weeks"):
        it.quoted_lead_time_weeks = float(lg["quoted_lead_time_weeks"])
    for field in ("vendor_name", "origin_country", "origin_city", "ship_mode"):
        value = lg.get("vendor" if field == "vendor_name" else field)
        if value:
            setattr(it, field, value)
    if lg.get("route"):
        it.route = services.canonical_route(lg["route"])
        it.lane_code = services.lane_for(it.route)


def _confirm_packages(db: Session, p: Any, proposed: list[dict[str, Any]], chosen: list[str] | None) -> list[str]:
    """Create the chosen proposed packages (with their category when the spec named the equipment); skip existing codes."""
    made = []
    for k in proposed:
        if chosen is not None and k["code"] not in chosen:
            continue
        if db.scalar(select(Package).where(Package.project_id == p.id, Package.code == k["code"])):
            continue
        pkg = Package(project_id=p.id, code=k["code"], rfq_ref=f"RFQ-{k['code']}", title=k["title"],
                      **({"category": k["category"]} if k.get("category") else {}))
        db.add(pkg)
        db.flush()
        get_or_404(db, Document, k["spec_document_id"], "Document").package_id = pkg.id
        made.append(k["code"])
    return made


@router.post("/projects/{project_id}/proposals/confirm", response_model=None)
def confirm(project_id: str, body: ConfirmIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, list[Any]]:
    p = own_project(db, user, project_id)
    prop = _PROPOSALS.pop(p.id, {"packages": [], "items": []})
    made: dict[str, list[Any]] = {"packages": _confirm_packages(db, p, prop["packages"], body.package_codes), "items": []}
    for i in prop["items"]:
        if body.item_codes is not None and i["code"] not in body.item_codes:
            continue
        lg = i.get("log") or {}
        existing = db.scalar(select(Item).where(Item.project_id == p.id, Item.code == i["code"]))
        if existing is not None:              # Step 3: a schedule / log uploaded again updates the item, never duplicates it
            _update_item(existing, i, lg)
            made["items"].append(i["code"])
            continue
        route = services.canonical_route(lg["route"]) if lg.get("route") else []
        item_pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == (lg.get("package") or i["code"])))
        cat, rating = services.CATEGORY.get(i["code"], (None, None))
        db.add(
            Item(
                project_id=p.id,
                package_id=item_pkg.id if item_pkg else None,
                code=i["code"],
                name=i["name"],
                required_on_site=date.fromisoformat(i["required_on_site"]) if i.get("required_on_site") else None,
                total_float_days=int(i["total_float_days"]) if i.get("total_float_days") else None,
                vendor_name=lg.get("vendor"),
                origin_country=lg.get("origin_country"),
                origin_city=lg.get("origin_city"),
                ship_mode=lg.get("ship_mode"),
                category=cat,
                rating_class=rating,
                quoted_lead_time_weeks=float(lg["quoted_lead_time_weeks"]) if lg.get("quoted_lead_time_weeks") else None,
                route=route,
                lane_code=services.lane_for(route),
                is_import=bool(lg) and lg.get("origin_country", "India") != "India",
            )
        )
        made["items"].append(i["code"])
    db.commit()
    return made


# ------------------------------------------------------------------ packages
class PackageIn(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9-]+$")
    title: str
    category: str = "switchgear"


def pkg_out(k: Package) -> dict[str, Any]:
    return {
        "id": k.id,
        "code": k.code,
        "rfq_ref": k.rfq_ref,
        "title": k.title,
        "category": k.category,
        "status": k.status,
        "deadline": k.deadline,
        "grace_hours": k.grace_hours,
        "unsealed_at": k.unsealed_at,
        "opened_early_by": k.opened_early_by,
        "awarded_vendor": k.awarded_vendor,
        "award_reason": k.award_reason,
    }


@router.post("/projects/{project_id}/packages", response_model=None)
def create_package(project_id: str, body: PackageIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    code = body.code.upper()
    if db.scalar(select(Package).where(Package.project_id == p.id, Package.code == code)):
        raise HTTPException(409, f"Package {code} already exists.")
    pkg = Package(project_id=p.id, code=code, rfq_ref=f"RFQ-{code}", title=body.title, category=body.category)  # BR-02
    db.add(pkg)
    db.commit()
    return pkg_out(pkg)


@router.get("/projects/{project_id}/packages", response_model=None)
def list_packages(
    project_id: str,
    response: Response,
    limit: int | None = None,
    cursor: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> list[Any]:
    p = own_project(db, user, project_id)
    return paginate([pkg_out(k) for k in db.scalars(select(Package).where(Package.project_id == p.id))], response, limit, cursor)


@router.get("/packages/{package_id}", response_model=None)
def get_package(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    _, pkg = own_package(db, user, package_id)
    return pkg_out(pkg)


class PackagePatch(BaseModel):
    title: str | None = None
    category: str | None = None


@router.patch("/packages/{package_id}", response_model=None)
def patch_package(package_id: str, body: PackagePatch, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    _, pkg = own_package(db, user, package_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(pkg, k, v)
    db.commit()
    return pkg_out(pkg)


# ------------------------------------------------------------------ items
def item_out(i: Item, risk: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": i.id,
        "code": i.code,
        "name": i.name,
        "package_id": i.package_id,
        "required_on_site": i.required_on_site,
        "total_float_days": i.total_float_days,
        "date_needed": i.required_on_site is None,  # BR-51 / AC-02.1
        "vendor": i.vendor_name,
        "category": i.category,
        "rating_class": i.rating_class,
        "quoted_lead_time_weeks": i.quoted_lead_time_weeks,
        "submittal_state": i.submittal_state,
        "release_date": i.release_date,
        "ship_mode": i.ship_mode,
        "route": i.route,
        "lane_code": i.lane_code,
        "origin_city": i.origin_city,
        "install_days": i.install_days,
        "shipped_eta": i.shipped_eta, "eta_source": i.eta_source, "tracking": i.tracking,   # TRACK03 Step 10
        "risk": risk,
    }


@router.get("/projects/{project_id}/items", response_model=None)
def list_items(
    project_id: str,
    response: Response,
    limit: int | None = None,
    cursor: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> list[Any]:
    from app.conductor.workflow import latest_runs

    p = own_project(db, user, project_id)
    out = []
    items = list(db.scalars(select(Item).where(Item.project_id == p.id)))
    runs = latest_runs(db, p.id, "A7", [f"item:{i.code}" for i in items])  # W13: one query, not one per item
    for i in items:
        r = runs.get(f"item:{i.code}")
        risk = (
            {"p_late": r.envelope["result"]["p_late"], "rank_score": r.envelope["result"]["rank_score"]}
            if r and r.envelope and r.envelope["status"] == "ok"
            else None
        )
        out.append(item_out(i, risk))
    out.sort(key=lambda x: -(x["risk"] or {}).get("rank_score", -1))
    return paginate(out, response, limit, cursor)


class ItemPatch(BaseModel):
    required_on_site: date | None = None
    total_float_days: int | None = None
    quoted_lead_time_weeks: float | None = None
    category: str | None = None
    rating_class: str | None = None
    manufacturer_region: str | None = None
    ship_mode: str | None = None
    install_days: float | None = Field(default=None, ge=0, le=730)  # W5: site installation days for this item


@router.patch("/items/{item_id}", response_model=None)
def patch_item(item_id: str, body: ItemPatch, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.conductor import workflow

    p, it = own_item(db, user, item_id)
    changed = body.model_dump(exclude_unset=True)
    for k, v in changed.items():
        setattr(it, k, v)
    db.flush()
    if {"quoted_lead_time_weeks", "category", "rating_class", "manufacturer_region"} & set(changed):
        workflow.on_lead_time_needed(db, p, it)
    elif changed:
        from app.conductor.outbox import emit

        emit(db, "SCHEDULE_UPDATED", p, item_id=it.id)  # -> A7
    db.commit()
    return item_out(it)


# ------------------------------------------------------------------ documents
@router.post("/projects/{project_id}/documents", response_model=None)
async def upload_document(
    project_id: str,
    kind: str = Form(...),
    package_code: str | None = Form(None),
    vendor_name: str | None = Form(None),
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    pkg = None
    if package_code:
        pkg = db.scalar(select(Package).where(Package.project_id == p.id, Package.code == package_code))
        if pkg is None:
            raise HTTPException(404, f"Package {package_code} not found.")
    data = await file.read()
    doc = await run_in_threadpool(services.ingest_document, db, p, kind, file.filename or "upload.pdf", data, package=pkg, vendor_name=vendor_name)
    db.commit()
    return doc_out(doc)


def doc_out(d: Document) -> dict[str, Any]:
    return {
        "id": d.id,
        "filename": d.filename,
        "kind": d.kind,
        "pages": d.pages,
        "package_id": d.package_id,
        "item_id": d.item_id,
        "vendor_name": d.vendor_name,
        "mime": d.mime,
        "suspicious_content": d.suspicious_content or [],
        "meta": d.meta,
    }


@router.get("/projects/{project_id}/documents", response_model=None)
def list_documents(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    p = own_project(db, user, project_id)
    return [doc_out(d) for d in db.scalars(select(Document).where(Document.project_id == p.id))]


def _own_doc(db: Session, user: User, doc_id: str) -> Document:
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Document not found.")
    own_project(db, user, d.project_id)
    return d


@router.get("/documents/{doc_id}", response_model=None)
def get_document(doc_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    return doc_out(_own_doc(db, user, doc_id))


@router.get("/documents/{doc_id}/file", response_model=None)
def document_file(doc_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Response:
    d = _own_doc(db, user, doc_id)
    data = storage().get(d.storage_key)
    return Response(data, media_type=d.mime, headers={"Content-Disposition": f'inline; filename="{d.filename}"'})


@router.get("/documents/by-name/{project_id}/{filename}", response_model=None)
def document_by_name(project_id: str, filename: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    d = db.scalar(select(Document).where(Document.project_id == p.id, Document.filename == filename))
    if d is None:
        raise HTTPException(404, "Document not found.")
    return doc_out(d)


@router.get("/documents/{doc_id}/highlight", response_model=None)
def highlight(
    doc_id: str, page: int, line_start: int, line_end: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_session)
) -> dict[str, Any]:
    """Page + bbox list for the PDF viewer (UJ-08: every cell opens the PDF at the exact line)."""
    d = _own_doc(db, user, doc_id)
    parsed = services.load_parsed(d)
    pg = next((x for x in parsed.pages if x.number == page), None)
    if pg is None:
        raise HTTPException(404, "Page not found.")
    lines = [l for l in pg.lines if line_start <= l.n <= (line_end or line_start)]
    import pymupdf

    w, h = pymupdf.open(storage().path(d.storage_key))[page - 1].rect[2:]
    return {
        "document_id": d.id,
        "filename": d.filename,
        "page": page,
        "page_size": [w, h],
        "boxes": [{"line": l.n, "bbox": list(l.bbox), "text": l.text} for l in lines],
    }


@router.get("/documents/{doc_id}/page/{page}.png", response_model=None)
def page_png(doc_id: str, page: int, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Response:
    """Server-rendered page image for the in-app PDF viewer (bboxes are in PDF points; scale = 1.5)."""
    import pymupdf

    d = _own_doc(db, user, doc_id)
    doc = pymupdf.open(storage().path(d.storage_key))
    if not 1 <= page <= len(doc):
        raise HTTPException(404, "Page not found.")
    pix = doc[page - 1].get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5))
    return Response(pix.tobytes("png"), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
