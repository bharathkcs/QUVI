"""Real-data hooks (workstream A): CSV or XLSX imports of RFQs, bids, purchase orders, vendor registries and debarment lists.

Every endpoint validates the WHOLE file first and refuses it with the row numbers when a row is bad: nothing is half loaded.
`dry_run=true` validates and reports what would be created without writing. Imports are audited. Project imports need the
owner or approver role; the debarment list (shared by every project) needs an administrator.

    POST /api/v1/projects/{id}/import/rfq              package_code, item_code, item_name [package_title, category, rating_class,
                                                       manufacturer_region, quoted_lead_time_weeks, required_on_site]
    POST /api/v1/projects/{id}/import/vendors          name [email, gstin]
    POST /api/v1/projects/{id}/import/bids             package_code, vendor, total [currency, delivery_weeks, validity_days]
    POST /api/v1/projects/{id}/import/purchase-orders  item_code, vendor, po_date, quoted_weeks [delivered_on]
    POST /api/v1/imports/debarment                     name, source, date   (same file rules as /debarment/import)

Synthetic or real, a bid file creates sealed bids with a generated one-page quotation (the same wording the bid link
produces), so leveling reads it like any other bid and every number keeps a citation. Nothing here calls a model or a provider.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from collections.abc import Callable
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services
from app.agents.a1_intake.tokens import receipt_number
from app.agents.a5_lead_time import delivery_history as dh
from app.api.bid_form import form_pdf
from app.api.common import own_project
from app.auth import roles
from app.db import get_session
from app.deps import current_user
from app.security.spreadsheet import csv_text
from app.models import AuditLog, Bid, Item, Package, Project, User, Vendor

router = APIRouter(prefix="/api/v1")
log = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CURRENCIES = frozenset({"INR", "USD", "EUR", "GBP", "AED", "SAR", "CHF", "SGD", "JPY", "AUD", "CNY"})
MAX_TOTAL = 1e13
MAX_VALIDITY_DAYS = 3650
WRITE_ROLES = roles.AWARD_ROLES
NOT_ALLOWED = "Only the project owner or an approver can import data."


class ImportRefused(ValueError):
    """The file is refused; `problems` are the row-numbered messages shown to the user."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems[:5]))
        self.problems = problems


def read_table(data: bytes, filename: str) -> list[dict[str, str]]:
    """CSV (UTF-8) or XLSX bytes -> rows keyed by lower-case header. Size, row and format limits are enforced here."""
    if len(data) > MAX_BYTES:
        raise ImportRefused([f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB."])
    if filename.lower().endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        rows = _xlsx_rows(data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ImportRefused(["The file must be UTF-8 CSV or an XLSX workbook."]) from None
        rows = [list(r) for r in csv.reader(io.StringIO(text))]
    if len(rows) < 2:
        raise ImportRefused(["The file has no data rows."])
    if len(rows) - 1 > MAX_ROWS:
        raise ImportRefused([f"More than {MAX_ROWS} rows."])
    head = [(h or "").strip().lower().replace(" ", "_") for h in rows[0]]
    return [{h: (v or "").strip() for h, v in zip(head, r, strict=False) if h} | {"_row": str(i)}
            for i, r in enumerate(rows[1:], start=2) if any((c or "").strip() for c in r)]


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def _xlsx_rows(data: bytes) -> list[list[str]]:
    """First sheet of a workbook as a grid, through the hardened stdlib reader (zip-bomb, XXE and size limits)."""
    from app.parsing.xlsx import XlsxRejected, parse_xlsx
    try:
        doc = parse_xlsx(data)
    except XlsxRejected as e:
        raise ImportRefused([f"The XLSX file was refused: {e}"]) from None
    grid: dict[int, dict[int, str]] = {}
    first = doc.cells[0]["sheet"] if doc.cells else None
    for c in doc.cells:
        m = re.match(r"^([A-Z]+)(\d+)$", c["cell"])
        if c["sheet"] == first and m:
            v = c["value"]
            grid.setdefault(int(m.group(2)), {})[_col_index(m.group(1))] = f"{v:g}" if isinstance(v, float) else str(v)
    width = max((max(r) for r in grid.values()), default=0)
    return [[grid[n].get(i, "") for i in range(1, width + 1)] for n in sorted(grid)]


def _need(rows: list[dict[str, str]], cols: tuple[str, ...]) -> None:
    missing = [c for c in cols if c not in rows[0]]
    if missing:
        raise ImportRefused([f"Missing column(s): {', '.join(missing)}. Required: {', '.join(cols)}."])


def _num(raw: str, field: str, row: str, lo: float, hi: float) -> float:
    try:
        v = float(raw.replace(",", ""))
    except ValueError:
        raise ImportRefused([f"row {row}: {field} must be a number"]) from None
    if not lo < v <= hi:
        raise ImportRefused([f"row {row}: {field} must be above {lo:g} and at most {hi:g}"])
    return v


def _day(raw: str, field: str, row: str) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        raise ImportRefused([f"row {row}: {field} must be YYYY-MM-DD"]) from None


# ---------------------------------------------------------------- validators (pure: rows in, clean rows out)
def clean_rfq(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    _need(rows, ("package_code", "item_code", "item_name"))
    out, seen, problems = [], set(), []
    for r in rows:
        key = (r["package_code"], r["item_code"])
        if not r["package_code"] or not r["item_code"] or not r["item_name"]:
            problems.append(f"row {r['_row']}: package_code, item_code and item_name are required")
        elif key in seen:
            problems.append(f"row {r['_row']}: {r['item_code']} appears twice in {r['package_code']}")
        else:
            seen.add(key)
            try:
                out.append({**{k: r.get(k) or None for k in ("package_title", "category", "rating_class", "manufacturer_region")},
                            "package_code": r["package_code"][:40], "item_code": r["item_code"][:40], "item_name": r["item_name"][:200],
                            "quoted_lead_time_weeks": _num(r["quoted_lead_time_weeks"], "quoted_lead_time_weeks", r["_row"], 0, 520)
                            if r.get("quoted_lead_time_weeks") else None,
                            "required_on_site": _day(r.get("required_on_site", ""), "required_on_site", r["_row"])})
            except ImportRefused as e:
                problems += e.problems
    if problems:
        raise ImportRefused(problems)
    return out


def clean_vendors(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    _need(rows, ("name",))
    out, seen, problems = [], set(), []
    for r in rows:
        name, email, gstin = r["name"][:200], r.get("email", ""), r.get("gstin", "").upper()
        if not name:
            problems.append(f"row {r['_row']}: name is required")
        elif name.lower() in seen:
            problems.append(f"row {r['_row']}: {name} appears twice")
        elif email and not EMAIL.match(email):
            problems.append(f"row {r['_row']}: email is not an address")
        elif gstin and not GSTIN.match(gstin):
            problems.append(f"row {r['_row']}: gstin must be 15 characters in the GSTIN format")
        else:
            seen.add(name.lower())
            out.append({"name": name, "email": email or None, "gstin": gstin or None})
    if problems:
        raise ImportRefused(problems)
    return out


def clean_bids(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    _need(rows, ("package_code", "vendor", "total"))
    out, problems = [], []
    for r in rows:
        cur = (r.get("currency") or "INR").upper()
        if not r["package_code"] or not r["vendor"]:
            problems.append(f"row {r['_row']}: package_code and vendor are required")
        elif cur not in CURRENCIES:
            problems.append(f"row {r['_row']}: currency {cur} is not supported")
        else:
            try:
                out.append({"package_code": r["package_code"], "vendor": r["vendor"][:200], "currency": cur,
                            "total": _num(r["total"], "total", r["_row"], 0, MAX_TOTAL),
                            "delivery_weeks": _num(r.get("delivery_weeks") or "0.001", "delivery_weeks", r["_row"], 0, 520),
                            "validity_days": int(_num(r.get("validity_days") or "90", "validity_days", r["_row"], 0, MAX_VALIDITY_DAYS))})
            except ImportRefused as e:
                problems += e.problems
    if problems:
        raise ImportRefused(problems)
    return out


def clean_purchase_orders(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    _need(rows, ("item_code", "vendor", "po_date", "quoted_weeks"))
    out, problems = [], []
    for r in rows:
        try:
            po, delivered = _day(r["po_date"], "po_date", r["_row"]), _day(r.get("delivered_on", ""), "delivered_on", r["_row"])
            if po is None or not r["item_code"] or not r["vendor"]:
                raise ImportRefused([f"row {r['_row']}: item_code, vendor and po_date are required"])
            if delivered is not None and not po < delivered <= date.today():
                raise ImportRefused([f"row {r['_row']}: delivered_on must be after po_date and not in the future"])
            out.append({"item_code": r["item_code"], "vendor": r["vendor"][:200], "po_date": po, "delivered_on": delivered,
                        "quoted_weeks": _num(r["quoted_weeks"], "quoted_weeks", r["_row"], 0, 520)})
        except ImportRefused as e:
            problems += e.problems
    if problems:
        raise ImportRefused(problems)
    return out


# ---------------------------------------------------------------- writers
def _write_rfq(db: Session, project: Project, rows: list[dict[str, Any]]) -> dict[str, int]:
    project_id = project.id
    made = {"packages": 0, "items": 0, "skipped_existing": 0}
    pkgs = {p.code: p for p in db.scalars(select(Package).where(Package.project_id == project_id))}
    known = {i.code for i in db.scalars(select(Item).where(Item.project_id == project_id))}
    for r in rows:
        pkg = pkgs.get(r["package_code"])
        if pkg is None:
            pkg = Package(project_id=project_id, code=r["package_code"], rfq_ref=f"RFQ-{r['package_code']}",
                          title=r["package_title"] or r["package_code"], category=r["category"] or "switchgear")
            db.add(pkg)
            db.flush()
            pkgs[pkg.code] = pkg
            made["packages"] += 1
        if r["item_code"] in known:
            made["skipped_existing"] += 1
            continue
        known.add(r["item_code"])
        db.add(Item(project_id=project_id, package_id=pkg.id, code=r["item_code"], name=r["item_name"], category=r["category"],
                    rating_class=r["rating_class"], manufacturer_region=r["manufacturer_region"],
                    quoted_lead_time_weeks=r["quoted_lead_time_weeks"], required_on_site=r["required_on_site"]))
        made["items"] += 1
    return made


def _write_vendors(db: Session, project: Project, rows: list[dict[str, Any]]) -> dict[str, int]:
    project_id = project.id
    have = {v.name.lower(): v for v in db.scalars(select(Vendor).where(Vendor.project_id == project_id))}
    made = {"created": 0, "updated": 0}
    for r in rows:
        v = have.get(r["name"].lower())
        if v is None:
            db.add(Vendor(project_id=project_id, name=r["name"], email=r["email"], gstin=r["gstin"]))
            made["created"] += 1
            continue
        v.email, v.gstin = v.email or r["email"], v.gstin or r["gstin"]       # a registry fills blanks, it never overwrites
        made["updated"] += 1
    return made


def _write_bids(db: Session, project: Project, rows: list[dict[str, Any]]) -> dict[str, int]:
    pkgs = {p.code: p for p in db.scalars(select(Package).where(Package.project_id == project.id))}
    unknown = sorted({r["package_code"] for r in rows} - set(pkgs))
    if unknown:
        raise ImportRefused([f"package {c} is not in this project; import the RFQ first" for c in unknown])
    made = {"bids": 0}
    for r in rows:
        pkg = pkgs[r["package_code"]]
        pdf = form_pdf(r["vendor"], pkg, r["vendor"], r["total"], r["currency"], r["delivery_weeks"], r["validity_days"], {}, None)
        prev = db.scalar(select(Bid).where(Bid.package_id == pkg.id, Bid.vendor_name == r["vendor"]).order_by(Bid.version.desc()).limit(1))
        version = (prev.version + 1) if prev else 1
        doc = services.ingest_document(db, project, "bid", f"import_{pkg.code}_{r['vendor'][:20]}_v{version}.pdf", pdf,
                                       package=pkg, vendor_name=r["vendor"])
        db.add(Bid(package_id=pkg.id, vendor_name=r["vendor"], source="upload", version=version, status="open" if pkg.unsealed_at else "sealed",
                   receipt_no=receipt_number(pkg.code, 0, version), document_ids=[doc.id],
                   form={"imported": True, "total": r["total"], "currency": r["currency"]}))
        made["bids"] += 1
    return made


def _write_pos(db: Session, project: Project, rows: list[dict[str, Any]]) -> dict[str, int]:
    project_id = project.id
    items = {i.code: i for i in db.scalars(select(Item).where(Item.project_id == project_id))}
    unknown = sorted({r["item_code"] for r in rows} - set(items))
    if unknown:
        raise ImportRefused([f"item {c} is not in this project; import the RFQ first" for c in unknown])
    made = {"purchase_orders": 0, "deliveries_recorded": 0}
    for r in rows:
        it = items[r["item_code"]]
        it.vendor_name, it.po_date, it.quoted_lead_time_weeks = r["vendor"], r["po_date"], r["quoted_weeks"]
        made["purchase_orders"] += 1
        if r["delivered_on"]:
            dh.record_delivery(db, it, r["delivered_on"])
            made["deliveries_recorded"] += 1
    return made


# ---------------------------------------------------------------- routes
def _run(db: Session, user: User, project_id: str, file_bytes: bytes, filename: str, kind: str, dry_run: bool,
         clean: Callable[[list[dict[str, str]]], list[dict[str, Any]]],
         write: Callable[[Session, Project, list[dict[str, Any]]], dict[str, int]]) -> dict[str, Any]:
    p = own_project(db, user, project_id)
    roles.require_role(db, user, p, WRITE_ROLES, NOT_ALLOWED)
    try:
        rows = clean(read_table(file_bytes, filename))
        if dry_run:
            return {"kind": kind, "dry_run": True, "rows": len(rows), "written": None}
        written = write(db, p, rows)
    except (ImportRefused, dh.HistoryImportError) as e:
        db.rollback()
        problems = e.problems if isinstance(e, ImportRefused) else [str(e)]
        raise HTTPException(422, {"message": "The file was not imported.", "problems": problems[:50]}) from e
    db.add(AuditLog(actor=user.email, action=f"import.{kind}", target=project_id, before=None, after={"rows": len(rows), **written}))
    db.commit()
    log.info("import %s by %s: %d rows %s", kind, user.email, len(rows), written)
    return {"kind": kind, "dry_run": False, "rows": len(rows), "written": written}


def _importer(kind: str, clean: Callable[[list[dict[str, str]]], list[dict[str, Any]]],
              write: Callable[[Session, Project, list[dict[str, Any]]], dict[str, int]]) -> None:
    async def endpoint(project_id: str, dry_run: bool = Query(False), file: UploadFile = File(...),
                       user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        data = await file.read(MAX_BYTES + 1)
        return _run(db, user, project_id, data, file.filename or "upload.csv", kind, dry_run, clean, write)
    router.add_api_route(f"/projects/{{project_id}}/import/{kind}", endpoint, methods=["POST"], response_model=None)


_importer("rfq", clean_rfq, _write_rfq)
_importer("vendors", clean_vendors, _write_vendors)
_importer("bids", clean_bids, _write_bids)
_importer("purchase-orders", clean_purchase_orders, _write_pos)


@router.post("/imports/debarment", response_model=None)
async def import_debarment_table(replace: bool = False, file: UploadFile = File(...), user: User = Depends(current_user)) -> dict[str, Any]:
    """Admin only. CSV or XLSX with name, source, date; stored through the same path as /debarment/import."""
    from app.api import routes_w11
    if not roles.is_admin(user.email):
        raise HTTPException(403, "Only an administrator can change the debarment list.")
    data = await file.read(MAX_BYTES + 1)
    try:
        table = read_table(data, file.filename or "list.csv")
    except ImportRefused as e:
        raise HTTPException(422, {"message": "The file was not imported.", "problems": e.problems}) from e
    text = csv_text(["name", "source", "date"], [[r.get("name", ""), r.get("source", ""), r.get("date", "")] for r in table])
    up = UploadFile(file=io.BytesIO(text.encode("utf-8")), filename="debarment_import.csv")
    return await routes_w11.import_debarment(file=up, replace=replace, user=user)
