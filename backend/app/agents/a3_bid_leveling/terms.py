"""Bid term phrases as written on real quotes (TRACK03 Step 4): delivery periods, validity, warranty, equipment rating.

Every reader returns what one printed line states, or None. Nothing is inferred across lines here except a delivery
value printed under its own label ("Estimated Lead Time" ... "13-14 weeks"), which `extract.py` pairs up.
"""
from __future__ import annotations

import math
import re

_NUM = r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?"
_UNIT = r"(business\s+days|working\s+days|weeks?|wks?|days?|months?)"
_KEY = r"(?:delivery|despatch|dispatch|lead[- ]?time(?:\s+to\s+ship)?|shipment|ships?|ex-?works)"
KEYED_DELIVERY = re.compile(rf"\b{_KEY}\b[^.\d]{{0,40}}?{_NUM}\s*{_UNIT}\b", re.I)
_ANCHORED = re.compile(rf"{_NUM}\s*(weeks?|wks?)\s*(?:ARO\b|A\.R\.O|after\b|from\b|following\b|upon\b)", re.I)
_BARE_PERIOD = re.compile(rf"^\s*{_NUM}\s*(weeks?|wks?)\.?\s*$", re.I)
DELIVERY_LABEL = re.compile(rf"^\s*(?:estimated\s+)?{_KEY}\s*:?\s*$", re.I)
_NOT_DELIVERY = re.compile(r"after\s+start-?up|whichever\s+comes|warrant", re.I)
_BEFORE_IS_SUBMITTAL = re.compile(r"submittal|drawings?|approval\s+package", re.I)
_PER_WEEK = {"b": 1 / 5, "w": 1.0, "d": 1 / 7, "m": 52 / 12}   # business/working days, weeks, days, months


def _to_weeks(n: float, unit: str) -> int:
    u = unit.lower()
    per = _PER_WEEK["b"] if u.startswith(("business", "working")) else _PER_WEEK[u[0]]
    return max(1, math.floor(n * per + 0.5)) if n > 0 else 0


def _range(m: re.Match[str], unit: str) -> tuple[int, int]:
    lo = float(m.group(1))
    hi = float(m.group(2)) if m.group(2) else lo
    return _to_weeks(min(lo, hi), unit), _to_weeks(max(lo, hi), unit)


def delivery_period(text: str, keyed_ok: bool = True) -> tuple[int, int] | None:
    """(low, high) weeks a line states for delivery: 'Lead Time: 28-30 Weeks ARO', 'LEAD TIME 24-30 WEEKS',
    'Generator, 20-22 weeks from order date', 'ships 10 weeks after approval', 'in stock, 5-7 business days'.
    Submittal turnaround and warranty periods are not delivery."""
    if _NOT_DELIVERY.search(text):
        return None
    m = KEYED_DELIVERY.search(text) if keyed_ok else None
    if m:
        return _range(m, m.group(3))
    m = _ANCHORED.search(text)
    if m and not _BEFORE_IS_SUBMITTAL.search(text[:m.start()]):
        return _range(m, m.group(3))
    return None


def bare_period(text: str) -> tuple[int, int] | None:
    """A line that is only a period ('13-14 weeks'): the value under a 'Lead Time' label."""
    m = _BARE_PERIOD.match(text)
    return _range(m, m.group(3)) if m else None


_VALID_DAYS = re.compile(r"\b(?:valid(?:ity)?|good\s+for|firm\s+for)\b[^.\d]{0,45}?\(?(\d+)\)?[\s-]*(?:calendar\s+)?days\b", re.I)
_EXPIRES = re.compile(r"\bexpir(?:es|y|ation)\b[^.\d]{0,20}?(\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})", re.I)


def validity(text: str) -> tuple[str, str | int] | None:
    """('days', n) for 'valid for 30 days' / 'good for 30-days' / 'valid for ... thirty (30) days';
    ('date', '10/27/2019') for 'Quotation Expires: 10/27/2019'."""
    if (m := _VALID_DAYS.search(text)):
        return "days", int(m.group(1))
    if (m := _EXPIRES.search(text)):
        return "date", m.group(1)
    return None


def validity_conflict(statements: list[tuple[str, str | int]]) -> bool:
    """Two different day counts, or two different expiry dates (a date and a day count cannot be compared without the
    quote date, so they are not called a conflict)."""
    days = {v for k, v in statements if k == "days"}
    dates = {v for k, v in statements if k == "date"}
    return len(days) > 1 or len(dates) > 1


_WARRANTY_NUM = re.compile(r"\(?(\d+(?:\.\d+)?)\)?[\s-]*(?:extended\s+)?(years?|yrs?|months?|mos?)\b", re.I)


def warranty_months(text: str) -> float | None:
    """Months of warranty a line states ('Standard 2-Year Limited Warranty', '(3) Year Warranty', '4 EXTENDED YR
    WARRANTY', 'Warranty: 18 months'); the shorter when one line gives two limbs."""
    if not re.search(r"warrant", text, re.I):
        return None
    vals = [float(n) * (12 if u.lower().startswith("y") else 1) for n, u in _WARRANTY_NUM.findall(text)]
    return min(vals) if vals else None


_RATING = re.compile(r"(?<![\d.])(\d{1,5}(?:\.\d+)?)\s*(e?kw|kva)\b(?!\s*(?:-|–|to)\s*\d)", re.I)


def rating(text: str) -> tuple[float, str] | None:
    """The first kW / kVA rating on a line ('350 kW', 'C-13,350KW', '1500 kVA', '180 ekW'); ranges are skipped."""
    for m in _RATING.finditer(text):
        if re.search(r"(?:-|–|to)\s*$", text[:m.start()]):
            continue                              # upper end of a range ('680 kW - 1000 kW')
        return float(m.group(1)), "kVA" if m.group(2).lower() == "kva" else "kW"
    return None
