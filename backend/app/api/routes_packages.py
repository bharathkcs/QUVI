"""Bid links and portal (UJ-03, UJ-04), bids, vendors (UJ-07), leveling (UJ-08), clarifications, decisions."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, overload

from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import scope_template
from app import runtime_config, services
from app.agents.a1_intake import rfq_form
from app.agents.a1_intake.files import UploadRejected, bid_kind, check_files, check_xlsx, unparsed_warnings
from app.agents.a1_intake.tokens import hash_token, new_token, receipt_number
from app.api.bid_form import form_pdf as form_pdf
from app.api.common import get_or_404, own_package, own_project
from app.conductor import events, workflow
from app.db import get_session
from app.deps import current_user
from app.models import Bid, Clarification, Decision, Document, Invite, Package, Project, User, Vendor, VendorCheck, now
from app.notify import service as notify

if TYPE_CHECKING:
    from fastapi import Response
    from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api/v1")


@overload
def _utc(dt: datetime) -> datetime: ...
@overload
def _utc(dt: datetime | None) -> datetime | None: ...
def _utc(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))


# ------------------------------------------------------------------ invites (UJ-03)
_SCOPE_FORM: TypeAdapter[dict[str, dict[str, Any]]] = TypeAdapter(dict[str, dict[str, Any]])   # portal scope checklist


class VendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr


class InvitesIn(BaseModel):
    vendors: list[VendorIn]
    deadline: datetime
    grace_hours: int = Field(default=0, ge=0, le=72)
    message: str | None = None


_TOKENS: dict[str, str] = {}      # invite_id -> raw token, kept in memory only until "send" (never persisted)


def invite_out(i: Invite) -> dict[str, Any]:
    return {"id": i.id, "vendor": i.vendor_name, "email": i.email, "status": i.status, "sent_at": i.sent_at, "opened_at": i.opened_at,
            "submitted_at": i.submitted_at, "expires_at": i.expires_at, "reminded_at": i.reminded_at}


def _email_for(db: Session, pkg: Package, inv: Invite, link: str, user: User) -> tuple[str, str]:
    deadline = _utc(pkg.deadline)
    if deadline is None:
        raise HTTPException(409, "Set the bid deadline before sending invites.")
    fmt = {"rfq_ref": pkg.rfq_ref, "title": pkg.title, "deadline": deadline.strftime("%d %b %Y %H:%M UTC"),
           "vendor": inv.vendor_name, "link": link, "sender": user.name}
    return (runtime_config.get(db, "templates.invite_v1.subject").format(**fmt),     # AC-03.3 subject carries RFQ-...
            runtime_config.get(db, "templates.invite_v1.body").format(**fmt))


@router.post("/packages/{package_id}/invites", response_model=None)
def create_invites(package_id: str, body: InvitesIn, request: Request, user: User = Depends(current_user),
                   db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    _, pkg = own_package(db, user, package_id)
    if not runtime_config.get(db, "features.bid_links"):
        raise HTTPException(403, "Bid links are turned off by the administrator.")
    pkg.deadline, pkg.grace_hours, pkg.status = body.deadline, body.grace_hours, "open"
    out = []
    for v in body.vendors:
        tok, h = new_token()
        inv = Invite(package_id=pkg.id, vendor_name=v.name, email=str(v.email).lower(), token_hash=h,
                     expires_at=_utc(body.deadline) + timedelta(hours=body.grace_hours))
        db.add(inv)
        db.flush()
        _TOKENS[inv.id] = tok
        link = f"{str(request.base_url).rstrip('/')}/b/{tok}"
        subj, text = _email_for(db, pkg, inv, link, user)
        out.append({**invite_out(inv), "preview": {"subject": subj, "body": text}, "link": link})
    db.commit()
    return out


@router.post("/packages/{package_id}/invites/send", response_model=None)
def send_invites(package_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, list[str]]:
    _, pkg = own_package(db, user, package_id)
    sent = []
    for inv in db.scalars(select(Invite).where(Invite.package_id == pkg.id, Invite.status == "created")):
        tok = _TOKENS.pop(inv.id, None)
        if tok is None:                       # token lost (restart): issue a fresh one; the old hash is replaced
            tok, inv.token_hash = new_token()
        subj, text = _email_for(db, pkg, inv, f"{str(request.base_url).rstrip('/')}/b/{tok}", user)
        notify.send_email(inv.email, subj, text)
        inv.status, inv.sent_at = "invited", now()
        sent.append(inv.vendor_name)
    db.commit()
    return {"sent": sent}


@router.get("/packages/{package_id}/invites", response_model=None)
def list_invites(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    _, pkg = own_package(db, user, package_id)
    return [invite_out(i) for i in db.scalars(select(Invite).where(Invite.package_id == pkg.id))]


@router.post("/invites/{invite_id}/link", response_model=None)
def new_link(invite_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    """A fresh private bid link for a supplier who has not bid yet, to copy and send yourself. Only the token's hash is
    stored, so the old link cannot be shown again: it is replaced and stops working."""
    inv = db.get(Invite, invite_id)
    if inv is None:
        raise HTTPException(404, "Invite not found.")
    own_package(db, user, inv.package_id)
    if inv.status in ("submitted", "updated", "declined"):
        raise HTTPException(409, "This supplier has already responded; their link is kept.")
    tok, inv.token_hash = new_token()
    _TOKENS.pop(inv.id, None)
    _TOKENS[inv.id] = tok
    db.commit()
    return {**invite_out(inv), "link": f"{str(request.base_url).rstrip('/')}/b/{tok}"}


@router.post("/invites/{invite_id}/remind", response_model=None)
def remind(invite_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    inv = db.get(Invite, invite_id)
    if inv is None:
        raise HTTPException(404, "Invite not found.")
    _, pkg = own_package(db, user, inv.package_id)
    if inv.status in ("submitted", "updated", "declined"):
        raise HTTPException(409, "This vendor has already responded.")
    notify.send_email(
        inv.email,
        *runtime_config.render_template(
            db,
            "reminder_v1",
            {
                "rfq_ref": pkg.rfq_ref,
                "title": pkg.title,
                "deadline": f"{_utc(pkg.deadline):%d %b %Y %H:%M UTC}",
                "vendor": inv.vendor_name,
                "sender": user.name,
            },
        ),
    )
    inv.reminded_at = now()
    db.commit()
    return invite_out(inv)


# ------------------------------------------------------------------ public portal (UJ-04)
def _invite_by_token(db: Session, token: str) -> tuple[Invite, Package]:
    inv = db.scalar(select(Invite).where(Invite.token_hash == hash_token(token)))
    if inv is None:
        raise HTTPException(404, "This bid link is not valid.")
    return inv, get_or_404(db, Package, inv.package_id, "Package")


def _closed(inv: Invite) -> bool:
    expires = _utc(inv.expires_at)
    return expires is not None and now() > expires


@router.get("/portal/{token}", response_model=None)
def portal(token: str, db: Session = Depends(get_session)) -> dict[str, Any]:
    inv, pkg = _invite_by_token(db, token)
    if inv.opened_at is None:
        inv.opened_at = now()
        if inv.status in ("created", "invited"):
            inv.status = "opened"
        db.commit()
    proj = get_or_404(db, Project, pkg.project_id, "Project")
    specs = db.scalars(select(Document).where(Document.package_id == pkg.id, Document.kind == "spec"))

    scope = [l for l in scope_template(pkg.category).get("scope_lines", [])]
    shared = db.scalars(select(Clarification).where(Clarification.package_id == pkg.id, Clarification.shared_with_all.is_(True)))
    versions = db.scalars(select(Bid).where(Bid.invite_id == inv.id).order_by(Bid.version))
    return {
        "project": proj.name,
        "package": {"code": pkg.code, "rfq_ref": pkg.rfq_ref, "title": pkg.title},
        "vendor": inv.vendor_name,
        "deadline": pkg.deadline,
        "closes_at": inv.expires_at,
        "closed": _closed(inv),
        "message": "Bidding has closed." if _closed(inv) else None,  # AC-04.2
        "spec_files": [{"id": d.id, "filename": d.filename} for d in specs],
        "scope_lines": [{"code": l["code"], "description": l["description"]} for l in scope],
        "boq_lines": rfq_form.boq_lines(db, pkg),
        "language_options": rfq_form.LANGUAGE_OPTIONS,  # A1-05 RFQ form
        "treatments": list(rfq_form.TREATMENTS),
        "clarifications": [{"question": c.question, "answer": c.answer} for c in shared],
        "submissions": [{"version": b.version, "receipt_no": b.receipt_no, "received_at": b.received_at} for b in versions],
    }


@router.get("/portal/{token}/files/{document_id}", response_model=None)
def portal_file(token: str, document_id: str, db: Session = Depends(get_session)) -> Response:
    from fastapi.responses import Response

    inv, pkg = _invite_by_token(db, token)
    d = db.get(Document, document_id)
    if d is None or d.package_id != pkg.id or d.kind != "spec":  # a link only reaches its own package's spec
        raise HTTPException(404, "File not found.")
    return Response(
        __import__("app.storage", fromlist=["storage"]).storage().get(d.storage_key),
        media_type=d.mime,
        headers={"Content-Disposition": f'attachment; filename="{d.filename}"'},
    )


_SEPARATE_TREATMENTS = ("included", "excluded", "priced_separately")


def _open_invite(db: Session, token: str) -> tuple[Invite, Package]:
    inv, pkg = _invite_by_token(db, token)
    if _closed(inv) or pkg.status not in ("open", "draft"):
        raise HTTPException(403, "Bidding has closed.")  # AC-04.2
    return inv, pkg


def _validate_scope(scope: str) -> dict[str, dict[str, Any]]:
    try:  # W8: schema-validated form JSON
        scope_v = _SCOPE_FORM.validate_json(scope)
    except ValidationError:
        raise HTTPException(422, "Scope checklist is not valid.") from None
    for k, v in scope_v.items():
        if v.get("treatment") not in _SEPARATE_TREATMENTS or (
            v["treatment"] == "priced_separately" and not isinstance(v.get("amount"), (int, float))
        ):
            raise HTTPException(422, f"Scope line '{k}': choose Included, Excluded or Priced separately with an amount.")
    return scope_v


def _validate_rfq_form(
    db: Session, pkg: Package, scope_v: dict[str, dict[str, Any]], lines: str | None, preferred_language: str | None
) -> tuple[Any, Any]:
    """A1-05: the RFQ collection form (when `lines` is sent). Returns (language, validated BOQ lines or None)."""
    try:
        lang = rfq_form.check_language(preferred_language)
        if lines is None:
            return lang, None

        codes = [s["code"] for s in scope_template(pkg.category).get("scope_lines", [])]
        rfq_form.require_full_scope(scope_v, codes)
        return lang, rfq_form.validate_lines(lines, rfq_form.boq_lines(db, pkg))
    except rfq_form.FormInvalid as e:
        raise HTTPException(422, str(e)) from None


def _store_portal_bid(
    db: Session, inv: Invite, pkg: Package, version: int, idx: int, form: dict[str, Any], doc_ids: list[str], resubmission: bool
) -> Bid:
    bid = Bid(
        package_id=pkg.id,
        invite_id=inv.id,
        vendor_name=inv.vendor_name,
        source="portal",
        version=version,
        status="sealed",
        receipt_no=receipt_number(pkg.code, idx, version),
        form=form,
        document_ids=doc_ids,
    )
    db.add(bid)
    inv.status, inv.submitted_at = ("updated" if resubmission else "submitted"), now()
    db.flush()
    return bid


def _announce_receipt(db: Session, inv: Invite, pkg: Package, proj: Project, bid: Bid, version: int) -> None:
    notify.send_email(
        inv.email,
        *runtime_config.render_template(
            db,
            "receipt_v1",
            {
                "receipt_no": bid.receipt_no,
                "rfq_ref": pkg.rfq_ref,
                "title": pkg.title,
                "version": version,
                "received_at": f"{bid.received_at:%d %b %Y %H:%M UTC}",
            },
        ),
    )
    events.publish(
        "bid.received", {"project_id": proj.id, "subject": f"package:{pkg.code}", "summary": f"{inv.vendor_name} submitted version {version}"}
    )  # BID_RECEIVED


def _portal_form(
    db: Session, pkg: Package, legal_name: str, tax_id: str | None, contact_person: str, phone: str, total_price: float,
    currency: str, delivery_weeks: float, validity_days: int, scope_v: dict[str, dict[str, Any]], boq_v: Any, lang: str | None,
) -> tuple[int, dict[str, Any]]:
    idx = len(list(db.scalars(select(Invite).where(Invite.package_id == pkg.id)))) or 1
    form: dict[str, Any] = {
        "identity": {"legal_name": legal_name, "gstin": tax_id},
        "contact_person": contact_person,
        "phone": phone,
        "total_price": total_price,
        "currency": currency,
        "delivery_weeks": delivery_weeks,
        "validity_days": validity_days,
        "scope": scope_v,
    }
    if boq_v is not None:
        form["lines"] = boq_v  # A1-05: price / lead time / basis per BOQ line
    if lang:
        form["preferred_language"] = lang  # A1-06: language of the order confirmation
    return idx, form


@router.post("/portal/{token}/submit", response_model=None)
async def portal_submit(
    token: str,
    legal_name: str = Form(..., min_length=2),
    tax_id: str | None = Form(None),
    contact_person: str = Form(...),
    phone: str = Form(...),
    total_price: float = Form(..., gt=0),
    currency: str = Form("INR"),
    delivery_weeks: float = Form(..., gt=0),
    validity_days: int = Form(..., gt=0),
    scope: str = Form("{}"),
    files: list[UploadFile] = File(default=[]),
    lines: str | None = Form(None, max_length=200_000),
    preferred_language: str | None = Form(None),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    inv, pkg = _open_invite(db, token)
    scope_v = _validate_scope(scope)
    lang, boq_v = _validate_rfq_form(db, pkg, scope_v, lines, preferred_language)
    raw = [(f.filename or "file", await f.read()) for f in files]
    try:
        safe = check_files(raw)  # type by content, size, zip safety, virus scan
        check_xlsx(safe)  # A1-03: XLSX limits (bomb, XXE, traversal) before storing
    except UploadRejected as e:
        raise HTTPException(422, str(e)) from None
    proj = get_or_404(db, Project, pkg.project_id, "Project")
    doc_ids = [
        services.ingest_document(db, proj, bid_kind(sf), sf.name, sf.data, package=pkg, vendor_name=inv.vendor_name).id for sf in safe
    ]
    prev = db.scalar(select(Bid).where(Bid.invite_id == inv.id).order_by(Bid.version.desc()).limit(1))
    version = (prev.version + 1) if prev else 1
    if not any(sf.kind in ("pdf", "xlsx") for sf in safe):  # form-only bid: the declared form becomes the evidence document
        pdf = form_pdf(inv.vendor_name, pkg, legal_name, total_price, currency, delivery_weeks, validity_days, scope_v, boq_v)
        d = services.ingest_document(
            db, proj, "bid", f"bid_form_{pkg.code}_{inv.id[:6]}_v{version}.pdf", pdf, package=pkg, vendor_name=inv.vendor_name
        )
        doc_ids.append(d.id)
    idx, form = _portal_form(db, pkg, legal_name, tax_id, contact_person, phone, total_price, currency, delivery_weeks,
                             validity_days, scope_v, boq_v, lang)
    bid = _store_portal_bid(db, inv, pkg, version, idx, form, doc_ids, resubmission=prev is not None)
    _announce_receipt(db, inv, pkg, proj, bid, version)
    db.commit()
    return {
        "receipt_no": bid.receipt_no,
        "version": version,
        "received_at": bid.received_at,
        "files": [s.name for s in safe],
        "warnings": unparsed_warnings(safe),
    }


class QuestionIn(BaseModel):
    question: str = Field(min_length=5, max_length=2000)


@router.post("/portal/{token}/question", response_model=None)
def portal_question(token: str, body: QuestionIn, db: Session = Depends(get_session)) -> dict[str, str]:
    inv, pkg = _invite_by_token(db, token)
    if _closed(inv):
        raise HTTPException(403, "Bidding has closed.")
    c = Clarification(package_id=pkg.id, invite_id=inv.id, question=body.question)
    db.add(c)
    db.add(
        Decision(
            project_id=pkg.project_id,
            decision_type="clarification",
            subject={"package_code": pkg.code, "clarification_id": None, "summary": f"{inv.vendor_name} asked: {body.question[:120]}"},
        )
    )
    db.flush()
    db.commit()
    return {"id": c.id, "status": "received"}


# ------------------------------------------------------------------ bids
@router.get("/packages/{package_id}/bids", response_model=None)
def list_bids(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    """A1 output. Sealed bids show who and when, never contents (AC-06.1)."""
    _, pkg = own_package(db, user, package_id)
    invites = list(db.scalars(select(Invite).where(Invite.package_id == pkg.id)))
    bids = []
    for b in db.scalars(select(Bid).where(Bid.package_id == pkg.id).order_by(Bid.received_at)):
        deadline, received = _utc(pkg.deadline), _utc(b.received_at)
        late = deadline is not None and received is not None and received > deadline
        row = {
            "id": b.id,
            "vendor": b.vendor_name,
            "source": b.source,
            "version": b.version,
            "status": b.status,
            "receipt_no": b.receipt_no,
            "received_at": b.received_at,
            "late": late,
        }
        if b.status == "open":
            row |= {"document_ids": b.document_ids, "form": b.form}
        bids.append(row)
    submitted = {b["vendor"] for b in bids}
    return {
        "package_code": pkg.code,
        "deadline": pkg.deadline,
        "status": pkg.status,
        "bids": bids,
        "not_yet_submitted": [i.vendor_name for i in invites if i.vendor_name not in submitted and i.status != "declined"],
        "tracker": [invite_out(i) for i in invites],
    }


class UploadBidIn(BaseModel):
    vendor_name: str


def store_uploaded_bid(db: Session, proj: Project, pkg: Package, vendor_name: str, filename: str, data: bytes) -> Bid:
    """Parse the file, store it and add the bid as the supplier's next version (sealed until the package opens)."""
    d = services.ingest_document(db, proj, "bid", filename, data, package=pkg, vendor_name=vendor_name)
    prev = db.scalar(select(Bid).where(Bid.package_id == pkg.id, Bid.vendor_name == vendor_name).order_by(Bid.version.desc()).limit(1))
    v = (prev.version + 1) if prev else 1
    b = Bid(
        package_id=pkg.id,
        vendor_name=vendor_name,
        source="upload",
        version=v,
        receipt_no=receipt_number(pkg.code, 0, v),
        document_ids=[d.id],
        status="open" if pkg.unsealed_at else "sealed",
    )
    db.add(b)
    db.flush()
    return b


def bid_out(b: Bid) -> dict[str, Any]:
    return {"id": b.id, "receipt_no": b.receipt_no, "version": b.version, "status": b.status}


@router.post("/packages/{package_id}/bids/upload", response_model=None)
async def upload_bid(
    package_id: str,
    vendor_name: str = Form(...),
    file: UploadFile = File(...),
    background: bool = Query(False),
    idempotency_key: str | None = Header(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_session),
) -> dict[str, Any] | JSONResponse:
    """Manual upload of a bid received another way; stored sealed like any other.
    `?background=true`: answers 202 {job_id} at once and parses the file in a background job (Step 1)."""
    proj, pkg = own_package(db, user, package_id)
    vendor_name = vendor_name.strip()[:120]
    if not vendor_name:
        raise HTTPException(422, "Enter the supplier's name.")
    data = await file.read()
    if background:
        from app.api import job_handlers
        job = await run_in_threadpool(job_handlers.queue_bid_upload, db, proj, pkg, user, vendor_name, file.filename or "bid.pdf",
                                      data, idempotency_key)
        return job_handlers.accepted(job)
    b = await run_in_threadpool(store_uploaded_bid, db, proj, pkg, vendor_name, file.filename or "bid.pdf", data)
    db.commit()
    return bid_out(b)


class OpenEarlyIn(BaseModel):
    reason: str = Field(min_length=3)


def open_package_early(db: Session, proj: Project, pkg: Package, who: str, actor: str, reason: str) -> None:
    pkg.opened_early_by = f"{who} at {now():%Y-%m-%d %H:%M UTC}: {reason}"  # AC-06.1 logged
    from app.models import AuditLog

    db.add(AuditLog(actor=actor, action="package.open_early", target=pkg.code, before=None, after=reason))
    workflow.on_bid_deadline_passed(db, proj, pkg, actor=actor)


@router.post("/packages/{package_id}/open-early", response_model=None)
def open_early(package_id: str, body: OpenEarlyIn, background: bool = Query(False), idempotency_key: str | None = Header(None),
               user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str] | JSONResponse:
    """Open the sealed bids now, then Vendor trust + Bid leveling. `?background=true`: 202 {job_id} (Step 1)."""
    proj, pkg = own_package(db, user, package_id)
    if background:
        from app.api import job_handlers
        return job_handlers.accepted(job_handlers.queue_open_early(db, proj, pkg, user, body.reason, idempotency_key))
    open_package_early(db, proj, pkg, f"{user.name} <{user.email}>", user.email, body.reason)
    db.commit()
    return {"status": pkg.status, "opened_early_by": pkg.opened_early_by or ""}


@router.post("/packages/{package_id}/close-now", response_model=None)
def close_now(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, str]:
    """Demo/test helper equal to the deadline passing."""
    proj, pkg = own_package(db, user, package_id)
    pkg.deadline = now() - timedelta(seconds=1)
    for i in db.scalars(select(Invite).where(Invite.package_id == pkg.id)):
        i.expires_at = pkg.deadline
    db.flush()
    workflow.on_bid_deadline_passed(db, proj, pkg, actor=user.email)
    db.commit()
    return {"status": pkg.status}


# ------------------------------------------------------------------ vendors (A2)
def vendor_out(db: Session, v: Vendor, with_checks: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": v.id,
        "name": v.name,
        "label": v.label or "NOT_CHECKED",
        "ml_risk_score": v.ml_risk_score,
        "assessed_at": v.assessed_at,
        "gstin": v.gstin,
        "run_id": v.last_run_id,
    }
    if with_checks:
        out["checks"] = [
            {
                "type": c.check_type,
                "result": c.result,
                "value": c.value,
                "evidence": c.evidence_text,
                "source_name": c.source_name,
                "source_url": c.source_url,
                "checked_at": c.checked_at,
                "provider": c.provider,
            }
            for c in db.scalars(select(VendorCheck).where(VendorCheck.vendor_id == v.id))
        ]
        if v.last_run_id:
            from app.models import AgentRun

            r = db.get(AgentRun, v.last_run_id)
            out["assessment"] = r.envelope if r else None
    return out


@router.get("/packages/{package_id}/vendors", response_model=None)
def package_vendors(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    proj, pkg = own_package(db, user, package_id)
    names = {b.vendor_name for b in db.scalars(select(Bid).where(Bid.package_id == pkg.id))}
    vs = [v for v in db.scalars(select(Vendor).where(Vendor.project_id == proj.id)) if v.name in names]
    known = {v.name for v in vs}
    out = [vendor_out(db, v) for v in vs] + [{"name": n, "label": "NOT_CHECKED"} for n in sorted(names - known)]
    order = {"HIGH_RISK": 0, "UNVERIFIED": 1, "VERIFIED": 2, "NOT_CHECKED": 3}
    return sorted(out, key=lambda x: (order.get(x["label"], 9), -(x.get("ml_risk_score") or 0)))


@router.get("/vendors/{vendor_id}", response_model=None)
def get_vendor(vendor_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    v = db.get(Vendor, vendor_id)
    if v is None:
        raise HTTPException(404, "Vendor not found.")
    own_project(db, user, v.project_id)
    return vendor_out(db, v, with_checks=True)


@router.get("/vendors/{vendor_id}/checks", response_model=None)
def vendor_checks(vendor_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> Any:
    return get_vendor(vendor_id, user, db)["checks"]


@router.post("/vendors/{vendor_id}/assess", response_model=None)
def assess_vendor(vendor_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    v = db.get(Vendor, vendor_id)
    if v is None:
        raise HTTPException(404, "Vendor not found.")
    proj = own_project(db, user, v.project_id)
    bid = db.scalar(select(Bid).where(Bid.vendor_name == v.name, Bid.status == "open").order_by(Bid.version.desc()).limit(1))
    pkg = db.get(Package, bid.package_id) if bid else None
    if not workflow.allowed(db, "A2", automatic=False):
        raise HTTPException(409, "Vendor Trust is paused by the administrator.")
    if bid is not None and pkg is not None:
        workflow.run_a2_for_package(db, proj, pkg, [bid], trigger="user")
    db.commit()
    return vendor_out(db, v, with_checks=True)


# ------------------------------------------------------------------ leveling (A3)
@router.get("/packages/{package_id}/leveling", response_model=None)
def get_leveling(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | None:
    proj, pkg = own_package(db, user, package_id)
    r = workflow.latest_run(db, proj.id, "A3", f"package:{pkg.code}")
    if r is None:
        raise HTTPException(404, "No comparison yet. It runs when bids close.")
    return r.envelope


def check_can_level(db: Session, pkg: Package) -> None:
    if pkg.unsealed_at is None:
        raise HTTPException(409, "Bids are still sealed. They open at the deadline, or use Open early.")  # AC-06.1
    if not workflow.allowed(db, "A3", automatic=False):
        raise HTTPException(409, "Bid Leveling is paused by the administrator.")


@router.post("/packages/{package_id}/leveling/run", response_model=None)
def run_leveling(package_id: str, background: bool = Query(False), idempotency_key: str | None = Header(None),
                 user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | JSONResponse | None:
    proj, pkg = own_package(db, user, package_id)
    check_can_level(db, pkg)
    if background:
        from app.api import job_handlers
        return job_handlers.accepted(job_handlers.queue_leveling(db, proj, pkg, user, idempotency_key))
    run = workflow.run_a3(db, proj, pkg, trigger="user")
    if run is None:
        raise HTTPException(422, "At least two opened bids are needed to compare.")
    db.commit()
    return run.envelope


# ------------------------------------------------------------------ clarifications
@router.get("/packages/{package_id}/clarifications", response_model=None)
def list_clar(package_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    _, pkg = own_package(db, user, package_id)
    out = []
    for c in db.scalars(select(Clarification).where(Clarification.package_id == pkg.id)):
        inv = db.get(Invite, c.invite_id) if c.invite_id else None
        out.append(
            {
                "id": c.id,
                "vendor": inv.vendor_name if inv else None,
                "question": c.question,
                "answer": c.answer,
                "shared_with_all": c.shared_with_all,
                "created_at": c.created_at,
            }
        )
    return out


class ClarPatch(BaseModel):
    answer: str
    shared_with_all: bool = False


@router.patch("/clarifications/{cid}", response_model=None)
def answer_clar(cid: str, body: ClarPatch, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    c = db.get(Clarification, cid)
    if c is None:
        raise HTTPException(404, "Clarification not found.")
    _, pkg = own_package(db, user, c.package_id)
    c.answer, c.shared_with_all = body.answer, body.shared_with_all
    recipients: list[Invite] = []
    if body.shared_with_all:
        recipients = list(db.scalars(select(Invite).where(Invite.package_id == pkg.id)))
    elif c.invite_id:
        recipients = [get_or_404(db, Invite, c.invite_id, "Invite")]
    ids = _queue_clarification(db, pkg, c, recipients)
    db.commit()
    _deliver(db, ids)
    return {"id": c.id, "answer": c.answer, "shared_with_all": c.shared_with_all}


def _queue_clarification(db: Session, pkg: Package, c: Clarification, recipients: list[Invite]) -> list[str]:
    """X-05: one outbox message per recipient, keyed by (clarification + invite, answer text, purpose)."""
    from app.conductor import outbox

    db.flush()
    ids = []
    for inv in recipients:
        subject, text = runtime_config.render_template(db, "clarification_v1", {"rfq_ref": pkg.rfq_ref, "question": c.question, "answer": c.answer})
        m = outbox.enqueue(
            db,
            "email",
            f"clarification:{c.id}:{inv.id}",
            outbox.answer_version(c.answer),
            "clarification_answer",
            {"to": inv.email, "subject": subject, "body": text},
        )
        ids.append(m.id)
    return ids


def _deliver(db: Session, ids: list[str]) -> None:
    if ids:
        from app.conductor import outbox

        outbox.run_message_worker(db, ids=ids)


class ClarIn(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    answer: str | None = Field(default=None, max_length=8000)
    vendor: str | None = None  # ask on behalf of one invited vendor (e.g. a phone call); None = buyer note
    shared_with_all: bool = False


@router.post("/packages/{package_id}/clarifications", status_code=201, response_model=None)
def create_clar(
    package_id: str, body: ClarIn, user: User = Depends(current_user), db: Session = Depends(get_session)
) -> dict[str, datetime | bool | str | None]:
    """Buyer records a clarification (from a call or meeting) or publishes a Q&A addendum; answered + shared → every vendor is told."""
    _, pkg = own_package(db, user, package_id)
    inv = None
    if body.vendor:
        inv = db.scalar(select(Invite).where(Invite.package_id == pkg.id, Invite.vendor_name == body.vendor))
        if inv is None:
            raise HTTPException(422, f"'{body.vendor}' is not invited to this package.")
    c = Clarification(
        package_id=pkg.id,
        invite_id=inv.id if inv else None,
        question=body.question.strip(),
        answer=(body.answer or "").strip() or None,
        shared_with_all=body.shared_with_all,
    )
    db.add(c)
    if c.answer:
        recipients = list(db.scalars(select(Invite).where(Invite.package_id == pkg.id))) if body.shared_with_all else [inv] if inv else []
        ids = _queue_clarification(db, pkg, c, recipients)
    else:
        ids = []
    db.commit()
    _deliver(db, ids)
    return {
        "id": c.id,
        "vendor": body.vendor,
        "question": c.question,
        "answer": c.answer,
        "shared_with_all": c.shared_with_all,
        "created_at": c.created_at,
    }


# ------------------------------------------------------------------ decisions
@router.get("/decisions/pending", response_model=None)
def pending(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    p = own_project(db, user, project_id)
    return [
        {"id": d.id, "type": d.decision_type, "subject": d.subject, "created_at": d.created_at}
        for d in db.scalars(select(Decision).where(Decision.project_id == p.id, Decision.status == "pending"))
    ]


from app.api.decision_helpers import DecisionIn, _apply_decision, _stale_award_response  # noqa: E402


@router.post("/decisions", response_model=None)
def decide(body: DecisionIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> JSONResponse | dict[str, str]:
    d = db.get(Decision, body.decision_id)
    if d is not None and d.decision_type == "award" and (award_project := db.get(Project, d.project_id)) is not None:
        from app.auth import roles  # W1: only an owner or approver may award (403 otherwise)

        roles.require_role(db, user, award_project, roles.AWARD_ROLES, "Only an owner or approver of this project can confirm an award.")
    if d is not None and (stale := _stale_award_response(db, user, d)) is not None:
        return stale
    if d is None or d.status != "pending":
        raise HTTPException(404, "No pending decision with that id.")
    proj = own_project(db, user, d.project_id)
    _apply_decision(db, user, proj, d, body)
    d.status, d.chosen, d.reason, d.decided_by, d.decided_at = "done", body.chosen, body.reason, user.email, now()
    db.commit()
    return {"id": d.id, "status": d.status, "chosen": d.chosen}
