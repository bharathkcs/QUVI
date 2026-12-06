"""A5-03: read a vendor's lead-time text into weeks, a date range and a quote basis.

Handles ISO calendar weeks ("CW 32 2027"), quarters ("Q3 2027"), durations ("16 weeks", "112 days", "6 months"),
ranges ("8-10 weeks": the upper value is used and the range is kept), and "from X" anchors (PO, drawing
approval, advance). A date that has two readings (03/04 = 3 April or 4 March) is flagged and never guessed."""
from __future__ import annotations
from typing import Any

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

BASES = ("ex_works", "fob", "delivered", "from_po", "from_drawing_approval", "from_advance")
WEEKS_PER_MONTH = 52 / 12

_SHIP_BASIS = [
    ("ex_works", re.compile(r"\b(?:ex[\s-]*works?|exw|ex[\s-]*factory)\b", re.I)),
    ("fob", re.compile(r"\b(?:fob|free\s+on\s+board|fca)\b", re.I)),
    ("delivered", re.compile(r"\b(?:delivered|ddp|dap|cip|to\s+site|at\s+site|door\s+delivery)\b", re.I)),
]
_ANCHORS = [
    ("drawing_approval", re.compile(r"\bfrom\s+(?:the\s+)?(?:date\s+of\s+)?(?:ga\s+|final\s+)?(?:drawings?|submittal)\s+approval\b", re.I)),
    ("advance", re.compile(r"\bfrom\s+(?:the\s+)?(?:date\s+of\s+)?(?:receipt\s+of\s+)?(?:the\s+)?advance(?:\s+payment)?\b", re.I)),
    ("po", re.compile(r"\b(?:from\s+(?:the\s+)?(?:date\s+of\s+)?(?:receipt\s+of\s+)?(?:po|purchase\s+order|order)|aro)\b", re.I)),
]
_ANCHOR_BASIS = {"drawing_approval": "from_drawing_approval", "advance": "from_advance", "po": "from_po"}

_NUM = r"(\d+(?:\.\d+)?)"
_DURATION = re.compile(_NUM + r"\s*(?:(?:-|–|—|to)\s*" + _NUM + r")?\s*(weeks?|wks?|w|days?|months?|mos?)\b", re.I)
_CW = re.compile(r"\b(?:cw|kw|wk|calendar\s+week)\s*(\d{1,2})(?:\s*[/,.\-]?\s*(\d{4}))?\b", re.I)
_QUARTER = re.compile(r"\bQ([1-4])\s*[/\-]?\s*(\d{4})\b|\b(\d{4})\s*[/\-]?\s*Q([1-4])\b", re.I)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NUM_DATE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b")


@dataclass(frozen=True)
class ParsedQuote:
    parsed_from: str
    weeks: float | None = None                       # upper value, in weeks (from ref_date when only a date is given)
    weeks_range: tuple[float, float] | None = None
    date_range: tuple[date, date] | None = None
    basis: str | None = None                         # one of BASES
    anchor: str | None = None                        # po | drawing_approval | advance
    ambiguous: bool = False
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"parsed_from": self.parsed_from, "weeks": self.weeks,
                "weeks_range": list(self.weeks_range) if self.weeks_range else None,
                "date_range": [d.isoformat() for d in self.date_range] if self.date_range else None,
                "basis": self.basis, "anchor": self.anchor, "ambiguous": self.ambiguous, "reasons": list(self.reasons)}


def _to_weeks(v: float, unit: str) -> float:
    u = unit.lower()
    if u.startswith("d"):
        return v / 7
    if u.startswith("m"):
        return v * WEEKS_PER_MONTH
    return v


def _basis(text: str) -> tuple[str | None, str | None]:
    ship = next((b for b, rx in _SHIP_BASIS if rx.search(text)), None)
    anchor = next((a for a, rx in _ANCHORS if rx.search(text)), None)
    return ship or (_ANCHOR_BASIS[anchor] if anchor else None), anchor


def _dates(text: str, ref: date | None, reasons: list[str]) -> tuple[tuple[date, date] | None, bool]:
    """(date_range, ambiguous) from a calendar week, a quarter or an explicit date."""
    m = _CW.search(text)
    if m:
        wk = int(m.group(1))
        if not m.group(2):
            reasons.append(f"'{m.group(0).strip()}' has no year; ask the vendor which year")
            return None, True
        yr = int(m.group(2))
        try:
            return (date.fromisocalendar(yr, wk, 1), date.fromisocalendar(yr, wk, 7)), False
        except ValueError:
            reasons.append(f"'{m.group(0).strip()}' is not a valid ISO week")
            return None, True
    m = _QUARTER.search(text)
    if m:
        q, yr = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(4)), int(m.group(3)))
        last = q * 3
        return (date(yr, last - 2, 1), date(yr, last, calendar.monthrange(yr, last)[1])), False
    m = _ISO_DATE.search(text)
    if m:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return (d, d), False
    m = _NUM_DATE.search(text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        yr_txt: str | None = m.group(3)
        if a <= 12 and b <= 12 and a != b:
            reasons.append(f"'{m.group(0)}' could be {a} {calendar.month_abbr[b]} or {b} {calendar.month_abbr[a]}; not guessed")
            return None, True
        if not yr_txt:
            reasons.append(f"'{m.group(0)}' has no year; ask the vendor which year")
            return None, True
        year = int(yr_txt) + (2000 if len(yr_txt) == 2 else 0)
        day, month = (a, b) if a > 12 or a == b else (b, a)
        try:
            d = date(year, month, day)
        except ValueError:
            reasons.append(f"'{m.group(0)}' is not a valid date")
            return None, True
        return (d, d), False
    return None, False


def parse_quote(text: str | None, ref_date: date | None = None) -> ParsedQuote:
    """Parse one lead-time phrase. `ref_date` (order or quote date) turns a delivery date into weeks."""
    raw = (text or "").strip()
    reasons: list[str] = []
    basis, anchor = _basis(raw)
    m = _DURATION.search(raw)
    if m:
        lo = _to_weeks(float(m.group(1)), m.group(3))
        hi = _to_weeks(float(m.group(2)), m.group(3)) if m.group(2) else lo
        lo, hi = min(lo, hi), max(lo, hi)
        rng = (round(lo, 2), round(hi, 2)) if m.group(2) else None
        return ParsedQuote(raw, weeks=round(hi, 2), weeks_range=rng, basis=basis, anchor=anchor, reasons=reasons)
    dr, amb = _dates(raw, ref_date, reasons)
    weeks = None
    if dr and ref_date:
        weeks = round(max((dr[1] - ref_date).days, 0) / 7, 2)
        if dr[1] < ref_date + timedelta(days=1):
            reasons.append("the quoted date is not after the reference date")
    return ParsedQuote(raw, weeks=weeks, date_range=dr, basis=basis, anchor=anchor, ambiguous=amb, reasons=reasons)
