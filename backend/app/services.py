"""Document ingestion, the demo project loader and the per-project Ask-why index."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any
from collections.abc import Callable

import csv
import hashlib
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.a1_intake.files import UploadRejected, check_files
from app.agents.a1_intake.tokens import receipt_number
from app.agents.a6_global_watch.agent import points
from functools import lru_cache

from app.config import REPO_ROOT, get_settings, load_yaml
from app.storage import storage
from app.conductor import workflow
from app.models import AgentRun, Bid, Document, Item, Package, Project, User
from app.parsing.pdf import parse_pdf
from app.rag.ask import Index
from app.rag.chunking import chunk_document
from app.rag.records import render

if TYPE_CHECKING:
    from app.parsing.pdf import ParsedDocument
    from app.parsing.xlsx import XlsxDocument

KINDS = {"spec", "bid", "submittal", "schedule", "procurement_log", "datasheet", "email_body", "other"}
MIME = {"pdf": "application/pdf", "csv": "text/csv", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "png": "image/png", "jpg": "image/jpeg",
        "txt": "text/plain"}


OCR_LOW_CONFIDENCE = 0.80          # a scanned page whose weakest line is below this is flagged to the user


def low_confidence_pages(parsed: Any) -> list[dict[str, Any]]:
    """Scanned pages read at low confidence, each with a plain message the UI can show as is."""
    out = []
    for pg in parsed.pages:
        c = pg.ocr_confidence if pg.ocr else None
        if c is not None and c < OCR_LOW_CONFIDENCE:
            out.append({"page": pg.number, "confidence": round(c, 2),
                        "message": f"Page {pg.number} was read at low confidence ({round(c * 100)}%); check its numbers against the original."})
    return out


def _detect_file_type(kind: str, filename: str, data: bytes, trusted_text: bool) -> str:
    """Content type, size and virus checks (AC-04.1); raises HTTPException for rejected uploads."""
    if trusted_text:
        return "txt"
    try:
        ftype = check_files([(filename, data)], get_settings().max_upload_mb)[0].kind
    except UploadRejected as e:
        raise HTTPException(415 if "type" in str(e) else 422, str(e)) from e
    if kind in ("spec", "bid", "submittal", "datasheet") and ftype != "pdf" and not (kind == "bid" and ftype == "xlsx"):
        raise HTTPException(415, "Specs, submittals and datasheets must be PDF; bids PDF or XLSX in this release.")
    return ftype


def _parse_xlsx_bid(filename: str, data: bytes) -> XlsxDocument:
    from app.parsing.xlsx import XlsxRejected, parse_xlsx

    try:
        return parse_xlsx(data, filename)
    except XlsxRejected as e:
        raise HTTPException(422, f"{filename}: XLSX not accepted ({e})") from None


def _parse_stored_pdf(storage_key: str, filename: str) -> ParsedDocument:
    from app.security.pdf_limits import PdfRejected, run_with_timeout

    try:  # W8: caps + time budget on a bounded worker pool
        return run_with_timeout(parse_pdf, storage().path(storage_key))
    except PdfRejected as e:
        raise HTTPException(422, f"{filename}: PDF not accepted ({e})") from None


def _flag_suspicious(items: list[dict[str, Any]], filename: str) -> list[dict[str, Any]]:
    return [dict(x, document=filename) for x in items]


def _read_pdf_facts(storage_key: str, filename: str, meta: dict[str, Any]) -> tuple[int, list[dict[str, Any]] | None]:
    """Parse the stored PDF; record OCR pages in `meta` and return (page count, suspicious lines)."""
    parsed = _parse_stored_pdf(storage_key, filename)
    if parsed.ocr_pages:
        meta["ocr_pages"] = parsed.ocr_pages
        if low := low_confidence_pages(parsed):
            meta["ocr_low_confidence_pages"] = low
    return len(parsed.pages), _flag_suspicious(parsed.suspicious, filename)


def ingest_document(
    db: Session,
    project: Project,
    kind: str,
    filename: str,
    data: bytes,
    package: Package | None = None,
    item: Item | None = None,
    vendor_name: str | None = None,
    meta: dict[str, Any] | None = None,
    trusted_text: bool = False,
) -> Document:
    if kind not in KINDS:
        raise HTTPException(422, f"Unknown document kind '{kind}'.")
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Document).where(Document.project_id == project.id, Document.sha256 == sha))
    if existing:
        return existing  # de-duplicate within the project
    ftype = _detect_file_type(kind, filename, data, trusted_text)
    # A1-03: xlsx bids are parsed (and safety-checked) before anything is stored
    xdoc = _parse_xlsx_bid(filename, data) if ftype == "xlsx" and kind == "bid" else None
    storage().put(f"{project.id}/{sha}", data)
    pages, suspicious = None, None
    meta = dict(meta or {})
    if xdoc is not None:
        pages, suspicious = len(xdoc.pages), _flag_suspicious(xdoc.suspicious, filename)
    if ftype == "pdf":
        pages, suspicious = _read_pdf_facts(f"{project.id}/{sha}", filename, meta)
    doc = Document(
        project_id=project.id,
        package_id=package.id if package else None,
        item_id=item.id if item else None,
        kind=kind,
        filename=filename,
        mime=MIME.get(ftype, "application/octet-stream"),
        sha256=sha,
        storage_key=f"{project.id}/{sha}",
        pages=pages,
        suspicious_content=suspicious,
        vendor_name=vendor_name,
        meta=meta or None,
    )
    db.add(doc)
    db.flush()
    if doc.suspicious_content:  # flagged lines point at the stored document (and page + bbox)
        doc.suspicious_content = [{**x, "document_id": doc.id} for x in doc.suspicious_content]
    return doc


@lru_cache(maxsize=256)
def _parse_cached(storage_key: str, ftype: str = "pdf") -> ParsedDocument | XlsxDocument:
    if ftype == "xlsx":  # A1-03
        from app.parsing.xlsx import parse_xlsx

        return parse_xlsx(storage().path(storage_key))
    return parse_pdf(storage().path(storage_key))  # parse cache by content hash (spec 11.5)


def load_parsed(doc: Document) -> Any:
    """Parse a stored PDF or XLSX bid (cached by content hash), restoring the original filename for citations."""
    import copy

    parsed = copy.deepcopy(_parse_cached(doc.storage_key, "xlsx" if doc.mime == MIME["xlsx"] else "pdf"))
    parsed.filename = doc.filename
    for sp in parsed.suspicious:
        sp["document"] = doc.filename
    return parsed


# ------------------------------------------------------------------ demo project
REGION = {"India": "India", "Germany": "Europe", "China": "East Asia", "Korea": "East Asia", "USA": "North America"}  # regions seen in training only
CATEGORY = {
    "SWG-01": ("MV switchgear", "15kV"),
    "CH-03": ("Chiller", "500TR"),
    "TX-02": ("Pad-mount transformer", "2500kVA"),
    "GEN-02": ("Diesel generator", "2MW"),
}


def canonical_route(route: str) -> list[str]:
    out = []
    for leg in route.split(">"):
        leg = leg.strip()
        p = next((p for p in points() if leg.lower() in [a.lower() for a in p["aliases"]] or leg == p["name"]), None)
        out.append(p["name"] if p else leg)
    return out


def lane_for(route: list[str]) -> str | None:
    for l in load_yaml("lanes.yaml")["lanes"]:
        if all(x in route for x in l["legs"][1:]) and l["legs"][0] in route:
            return str(l["code"])
    return None


def _demo_item(proj: Project, pkg: Package, code: str, lg: dict[str, str], sc: dict[str, str]) -> Item:
    route = canonical_route(lg["route"]) if lg.get("route") else []
    cat, rating = CATEGORY.get(code, (None, None))
    return Item(
        project_id=proj.id,
        package_id=pkg.id if code == "SWG-01" else None,
        code=code,
        name=lg.get("item_name") or sc.get("activity_name"),
        required_on_site=date.fromisoformat(sc["required_on_site"]) if sc.get("required_on_site") else None,
        total_float_days=int(sc["total_float_days"]) if sc.get("total_float_days") else None,
        origin_country=lg.get("origin_country"),
        origin_city=lg.get("origin_city"),
        ship_mode=lg.get("ship_mode"),
        vendor_name=lg.get("vendor"),
        category=cat,
        rating_class=rating,
        manufacturer_region=REGION.get(lg.get("origin_country", ""), None),
        quoted_lead_time_weeks=float(lg["quoted_lead_time_weeks"]) if lg.get("quoted_lead_time_weeks") else None,
        po_date=date.fromisoformat(lg["po_date"]) if lg.get("po_date") else None,
        submittal_state={"approved": "approved", "rejected_rev0": "rejected"}.get(lg.get("submittal_status", ""), "not_submitted"),
        release_date=date.fromisoformat(lg["po_date"]) + timedelta(weeks=6) if lg.get("submittal_status") == "approved" else None,
        route=route,
        lane_code=lane_for(route),
        is_import=lg.get("origin_country", "India") != "India",
    )


def _add_demo_items(db: Session, proj: Project, pkg: Package, d: Path) -> None:
    log = {r["item_code"]: r for r in csv.DictReader(open(d / "procurement_log.csv"))}
    sched = {r["item_code"]: r for r in csv.DictReader(open(d / "schedule.csv"))}
    for code in sorted(set(log) | set(sched)):
        db.add(_demo_item(proj, pkg, code, log.get(code, {}), sched.get(code, {})))
    db.flush()


_DEMO_VENDORS = [
    ("A", "Vendor A Switchgear Pvt Ltd (synthetic)"),
    ("B", "Vendor B Electricals (synthetic)"),
    ("C", "Vendor C Power Systems (synthetic)"),
]


def _add_demo_bids(db: Session, proj: Project, pkg: Package, d: Path, deadline: datetime) -> None:
    for i, (x, name) in enumerate(_DEMO_VENDORS, start=1):
        doc = ingest_document(db, proj, "bid", f"bid_vendor_{x}.pdf", (d / f"bid_vendor_{x}.pdf").read_bytes(), package=pkg, vendor_name=name)
        db.add(
            Bid(
                package_id=pkg.id,
                vendor_name=name,
                source="upload",
                receipt_no=receipt_number(pkg.code, i, 1),
                document_ids=[doc.id],
                received_at=deadline - timedelta(days=3 - i),
            )
        )  # received before the deadline


def _run_demo_workflow(db: Session, proj: Project, pkg: Package, spec: Document, d: Path, today: date | None) -> None:
    workflow.on_project_files_uploaded(db, proj, {"document_ids": [spec.id]})  # PROJECT_FILES_UPLOADED: owner, routes, aliases
    workflow.on_bid_deadline_passed(db, proj, pkg, actor="demo loader")  # BID_DEADLINE_PASSED -> A2, A3
    swg = db.scalar(select(Item).where(Item.project_id == proj.id, Item.code == "SWG-01"))
    if swg is None:
        raise RuntimeError("demo spec did not create item SWG-01")
    sub = ingest_document(db, proj, "submittal", "submittal_vendor_C.pdf", (d / "submittal_vendor_C.pdf").read_bytes(), package=pkg, item=swg)
    workflow.on_submittal_received(db, proj, swg, spec, sub)  # SUBMITTAL_RECEIVED -> A4 -> A5 -> A7 (-> A8)
    for it in db.scalars(select(Item).where(Item.project_id == proj.id, Item.code != "SWG-01")):
        workflow.on_lead_time_needed(db, proj, it, today=today)  # items already on order
    workflow.on_watch_poll(db, proj)  # demo feed


def load_demo_project(db: Session, user: User, today: date | None = None,
                      progress: Callable[[str, float], None] | None = None) -> Project:
    """Synthetic sample project from sample_docs/ (UJ-01 'Try the demo project'): bids are in and the
    deadline has passed, so the conductor unseals them, runs A2 and A3 and leaves the award for you."""
    d = REPO_ROOT / "sample_docs"
    proj = Project(name="Data Centre Phase 2 (synthetic demo)", site_city="Chennai", currency="INR", created_by=user.id, is_demo=True)
    db.add(proj)
    db.flush()
    deadline = datetime.now(timezone.utc) - timedelta(minutes=1)
    pkg = Package(
        project_id=proj.id, code="SWG-01", rfq_ref="RFQ-SWG-01", title="MV Switchgear 15 kV", category="switchgear", status="open", deadline=deadline
    )
    db.add(pkg)
    db.flush()
    step = progress or (lambda _stage, _frac: None)
    step("Reading the sample documents", 0.1)
    _add_demo_items(db, proj, pkg, d)
    spec = ingest_document(db, proj, "spec", "spec_26_13_00_MV_switchgear.pdf", (d / "spec_26_13_00_MV_switchgear.pdf").read_bytes(), package=pkg)
    _add_demo_bids(db, proj, pkg, d, deadline)
    for p in sorted((d / "datasheets").glob("*.pdf")):
        ingest_document(db, proj, "datasheet", p.name, p.read_bytes(), meta={"source_url": f"demo://datasheets/{p.name}"})
    db.flush()
    step("Running the agents", 0.35)
    _run_demo_workflow(db, proj, pkg, spec, d, today)
    return proj


# ------------------------------------------------------------------ Ask why index
_INDEX: dict[str, tuple[str, Index]] = {}


def project_index(db: Session, project: Project) -> Index:
    # W13: the cache key needs only ids. Loading every run's JSON envelope on each Ask (a cache hit almost always) was
    # the dominant cost of POST /ask under load; full rows are read below only when the index must be rebuilt.
    run_ids = list(db.scalars(select(AgentRun.id).where(AgentRun.project_id == project.id).order_by(AgentRun.started_at)))
    doc_ids = list(db.scalars(select(Document.id).where(Document.project_id == project.id, Document.mime == "application/pdf")))
    key = hashlib.sha256(("|".join(run_ids) + "|" + "|".join(doc_ids)).encode()).hexdigest()
    hit = _INDEX.get(project.id)
    if hit and hit[0] == key:
        return hit[1]
    runs = list(db.scalars(select(AgentRun).where(AgentRun.project_id == project.id).order_by(AgentRun.started_at)))
    docs = list(db.scalars(select(Document).where(Document.project_id == project.id, Document.mime == "application/pdf")))
    latest: dict[tuple[Any, ...], AgentRun] = {}
    for r in runs:
        latest[(r.agent, r.subject_key)] = r
    chunks = []
    for d in docs:
        chunks += chunk_document(
            load_parsed(d), d.id, {"kind": d.kind, "document_id": d.id, "package_id": d.package_id, "item_id": d.item_id, "vendor": d.vendor_name}
        )
    for r in latest.values():
        if not r.envelope:
            continue
        for c in render(r.envelope):
            c.meta["subject"] = r.subject_key
            kind, _, val = (r.subject_key or "").partition(":")
            if kind == "vendor" and val:
                c.meta["vendor"] = val
            chunks.append(c)
    idx = _build_index(project, chunks)
    _INDEX[project.id] = (key, idx)
    return idx


def _build_index(project: Project, chunks: list[Any]) -> Index:
    """Persist the chunks (spec 7.4 / 10.2) and build the retrieval index. Stable embeddings (bge-m3, hashing) are
    reused from the chunks table by text hash; persistence problems never stop Ask why from answering."""
    import logging

    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.rag import store
    from app.rag.embed import make_embedder

    embedder = make_embedder()
    engine = get_engine()
    factory = sessionmaker(engine, expire_on_commit=False)
    texts = [c.text for c in chunks]
    vecs = None
    row_ids = [store.row_id(project.id, c.id) for c in chunks]
    try:
        with factory() as s:
            if getattr(embedder, "stable", False) and texts:
                vecs, _ = store.embed_with_cache(s, embedder, texts)
            store.sync_chunks(s, project.id, chunks, vecs, embedder.name, persist_vectors=getattr(embedder, "stable", False))
            s.commit()
    except Exception:
        logging.getLogger("rag").exception("could not persist chunks for project %s", project.id)
    return Index(
        chunks,
        embeddings=vecs,
        embedder=embedder,
        row_ids=row_ids,
        project_id=project.id,
        session_factory=factory,
        pg=engine.dialect.name == "postgresql",
    )
