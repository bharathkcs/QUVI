"""A1-05: RFQ collection form in the supplier portal. The BOQ lines of the RFQ are pre-filled; the vendor gives price,
lead time and price basis per line, and must answer "included / excluded / priced separately" for every scope line.
Structured answers at the source remove most parsing errors. The old free form (no `lines`) is still accepted."""
from __future__ import annotations
from typing import Any

import json
import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, Package

LANGUAGE_OPTIONS = [{"code": "en", "label": "English"}, {"code": "hi", "label": "हिन्दी"}, {"code": "ta", "label": "தமிழ்"}]
TREATMENTS = ("included", "excluded", "priced_separately")
MAX_LINES = 1000
MAX_LEAD_WEEKS = 520
MAX_BASIS_CHARS = 60


class FormInvalid(ValueError):
    pass


def boq_lines(db: Session, pkg: Package) -> list[dict[str, Any]]:
    """RFQ BOQ lines ('Item 1: VCB panel, 10 nos') read from the package's spec documents."""
    from app import services
    from app.rules.leveling_commercial import parse_rfq_item
    out: list[dict[str, Any]] = []
    for d in db.scalars(select(Document).where(Document.package_id == pkg.id, Document.kind == "spec")):
        for ln in services.load_parsed(d).clean_lines():
            it = parse_rfq_item(ln.text)
            if it and all(o["item_no"] != it["item_no"] for o in out):
                out.append(it)
    return sorted(out, key=lambda r: r["item_no"])


def _num(v: Any, what: str, item_no: Any, hi: float | None = None) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 or (hi is not None and v > hi):
        raise FormInvalid(f"Item {item_no}: {what} must be a number greater than 0" + (f" and at most {hi:g}" if hi else "") + ".")
    return float(v)


def validate_lines(raw: str, boq: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every pre-filled BOQ line needs price, lead time (weeks) and basis. Returns the cleaned lines."""
    try:
        lines = json.loads(raw)
    except json.JSONDecodeError:
        raise FormInvalid("BOQ lines are not valid.") from None
    if not isinstance(lines, list) or len(lines) > MAX_LINES or not all(isinstance(x, dict) for x in lines):
        raise FormInvalid("BOQ lines are not valid.")
    known = {b["item_no"]: b for b in boq}
    out, seen = [], set()
    for x in lines:
        no = x.get("item_no")
        if isinstance(no, bool) or not isinstance(no, int) or (known and no not in known) or no in seen:
            raise FormInvalid(f"BOQ line {str(no)[:20]!r} is not a line of this RFQ (or is repeated).")
        seen.add(no)
        basis = x.get("basis")
        if not isinstance(basis, str) or not basis.strip() or len(basis.strip()) > MAX_BASIS_CHARS:
            raise FormInvalid(f"Item {no}: give the price basis (for example 'FOR site'), at most {MAX_BASIS_CHARS} characters.")
        out.append({"item_no": no, "item": known.get(no, {}).get("item"), "qty": known.get(no, {}).get("qty"),
                    "unit": known.get(no, {}).get("unit"), "price": _num(x.get("price"), "price", no),
                    "lead_time_weeks": _num(x.get("lead_time_weeks"), "lead time (weeks)", no, MAX_LEAD_WEEKS), "basis": basis.strip()})
    missing = [n for n in known if n not in seen]
    if missing:
        raise FormInvalid("Fill in price, lead time and basis for " + ", ".join(f"item {n}" for n in missing) + ".")
    return sorted(out, key=lambda r: r["item_no"])


def require_full_scope(scope: dict[str, Any], scope_codes: list[str]) -> None:
    """With the RFQ form, every scope line must be answered."""
    missing = [c for c in scope_codes if not isinstance(scope.get(c), dict) or scope[c].get("treatment") not in TREATMENTS]
    if missing:
        raise FormInvalid("Answer every scope line (included / excluded / priced separately). Missing: " + ", ".join(missing) + ".")


def check_language(lang: str | None) -> str | None:
    if lang is None or lang == "":
        return None
    if lang not in {o["code"] for o in LANGUAGE_OPTIONS}:
        raise FormInvalid("Preferred language must be one of en, hi, ta.")
    return lang
