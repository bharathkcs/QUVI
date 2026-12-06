"""W5: per-vendor delivery history (DB side). Rows come from delivered POs and from a CSV import; the A5 vendor slip
(history.vendor_slip_shift) turns them into a shrunk shift, and A2 shows the same numbers as its delivery row."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Item, VendorDeliveryHistory

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 20000
MAX_WEEKS = 520.0                       # ten years: anything above is a typo, not a lead time
REQUIRED_COLUMNS = ("vendor", "quoted_weeks", "actual_weeks")
OPTIONAL_COLUMNS = ("category", "item_code", "order_date")
DAYS_PER_WEEK = 7
DELIVERED_PO = "delivered_po"


class HistoryImportError(ValueError):
    """The CSV is refused; the message is safe to show to the user."""


def vendor_key(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def history_for(db: Session, vendor_name: str | None, before: date | None = None,
                project_id: str | None = None) -> list[dict[str, Any]]:
    """Past orders of one vendor as `{quoted_weeks, actual_weeks, ...}`; with `before`, only orders delivered by then
    (no look-ahead). Shared rows (admin CSV import, synthetic) count for every project; a delivered-PO row is recorded
    by a project user, so it counts only for that project (`project_id`), never in another tenant's estimates."""
    key = vendor_key(vendor_name)
    if not key:
        return []
    shared = VendorDeliveryHistory.source != DELIVERED_PO
    scope = or_(shared, VendorDeliveryHistory.project_id == project_id) if project_id else shared
    q = select(VendorDeliveryHistory).where(VendorDeliveryHistory.vendor_key == key, scope)
    rows = list(db.scalars(q.order_by(VendorDeliveryHistory.created_at)))
    out = [{"quoted_weeks": r.quoted_weeks, "actual_weeks": r.actual_weeks, "category": r.category, "source": r.source}
           for r in rows if before is None or r.delivered_on is None or r.delivered_on <= before]
    return out


def record_delivery(db: Session, item: Item, delivered_on: date, today: date | None = None) -> VendorDeliveryHistory:
    """A delivered PO: actual weeks = PO date to delivery date. Needs the vendor, the quote and the PO date. One row per
    item: recording again replaces the earlier row (idempotent), so repeated calls cannot inflate the vendor's history."""
    if not item.vendor_name or not item.quoted_lead_time_weeks or item.po_date is None:
        raise HistoryImportError("The item needs a vendor, a quoted lead time and a PO date before a delivery can be recorded.")
    if delivered_on <= item.po_date:
        raise HistoryImportError("The delivery date must be after the PO date.")
    if delivered_on > (today or date.today()):
        raise HistoryImportError("The delivery date cannot be in the future.")
    actual = (delivered_on - item.po_date).days / DAYS_PER_WEEK
    if actual > MAX_WEEKS:
        raise HistoryImportError(f"PO date to delivery is more than {MAX_WEEKS:g} weeks; check the dates.")
    q = select(VendorDeliveryHistory).where(VendorDeliveryHistory.source == DELIVERED_PO,
                                            VendorDeliveryHistory.project_id == item.project_id,
                                            VendorDeliveryHistory.item_code == item.code)
    for old in db.scalars(q):
        db.delete(old)
    row = VendorDeliveryHistory(vendor_key=vendor_key(item.vendor_name), vendor_name=item.vendor_name, project_id=item.project_id,
                                item_code=item.code, category=item.category, quoted_weeks=float(item.quoted_lead_time_weeks),
                                actual_weeks=round(actual, 2), order_date=item.po_date, delivered_on=delivered_on, source=DELIVERED_PO)
    db.add(row)
    db.flush()
    return row


def _weeks(raw: str, field: str, line: int) -> float:
    try:
        v = float(raw)
    except (TypeError, ValueError) as e:
        raise HistoryImportError(f"line {line}: {field} must be a number of weeks") from e
    if not 0 < v <= MAX_WEEKS:
        raise HistoryImportError(f"line {line}: {field} must be above 0 and at most {MAX_WEEKS:g} weeks")
    return v


def _order_date(raw: str | None, line: int) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as e:
        raise HistoryImportError(f"line {line}: order_date must be YYYY-MM-DD") from e


def parse_history_csv(data: bytes) -> list[dict[str, Any]]:
    """Validate the whole file first: a bad row refuses the import, nothing is half-loaded."""
    if len(data) > MAX_IMPORT_BYTES:
        raise HistoryImportError(f"The file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise HistoryImportError("The file must be UTF-8 CSV.") from e
    reader = csv.DictReader(io.StringIO(text))
    cols = {(c or "").strip().lower() for c in (reader.fieldnames or [])}
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        raise HistoryImportError(f"Missing column(s): {', '.join(missing)}. Required: {', '.join(REQUIRED_COLUMNS)}.")
    rows: list[dict[str, Any]] = []
    for i, raw in enumerate(reader, start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        if len(rows) >= MAX_IMPORT_ROWS:
            raise HistoryImportError(f"More than {MAX_IMPORT_ROWS} rows.")
        if not r.get("vendor"):
            raise HistoryImportError(f"line {i}: vendor is empty")
        order = _order_date(r.get("order_date"), i)
        actual = _weeks(r["actual_weeks"], "actual_weeks", i)
        rows.append({"vendor": r["vendor"][:200], "quoted_weeks": _weeks(r["quoted_weeks"], "quoted_weeks", i), "actual_weeks": actual,
                     "category": r.get("category") or None, "item_code": (r.get("item_code") or None),
                     "order_date": order, "delivered_on": order + timedelta(weeks=actual) if order else None})
    if not rows:
        raise HistoryImportError("The file has no data rows.")
    return rows


def import_history(db: Session, data: bytes, replace: bool = False) -> int:
    rows = parse_history_csv(data)
    if replace:
        for old in db.scalars(select(VendorDeliveryHistory).where(VendorDeliveryHistory.source == "csv_import")):
            db.delete(old)
    for r in rows:
        db.add(VendorDeliveryHistory(vendor_key=vendor_key(r["vendor"]), vendor_name=r["vendor"], category=r["category"],
                                     item_code=r["item_code"], quoted_weeks=r["quoted_weeks"], actual_weeks=r["actual_weeks"],
                                     order_date=r["order_date"], delivered_on=r["delivered_on"], source="csv_import"))
    db.flush()
    return len(rows)
