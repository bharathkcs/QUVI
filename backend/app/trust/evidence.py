"""Two-step evidence verifier (IMPROVEMENT_PLAN X-01).

Step 1: the quote must be found, whole-token, on the stated page.
Step 2: the printed value must sit inside the quote at a token boundary, and the
        number we use must equal the printed value (after unit conversion).

The printed text and the resolved number are kept as a pair. If the printed text
cannot be resolved, `value` is None and the evidence is marked unresolved: we
never guess. OCR evidence below the confidence threshold never auto-passes.
Nothing here calls a model.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Literal

from app.config import get_settings
from app.parsing.pdf import ParsedDocument
from app.rules.units import IncompatibleUnits, to_base
from app.trust.text import parse_number, token_in


class VerifyResult(str, Enum):
    VERIFIED = "VERIFIED"
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
    VALUE_NOT_IN_QUOTE = "VALUE_NOT_IN_QUOTE"
    LOW_OCR = "LOW_OCR"
    PAGE_MISSING = "PAGE_MISSING"


Source = Literal["text", "ocr", "table", "xlsx", "email_body"]


@dataclass(frozen=True)
class Evidence:
    doc_id: str
    page: int                                   # 1-based
    quote: str                                  # exact text as printed
    value_text: str                             # the printed value, e.g. "4,00,00,000"
    value: Decimal | None                       # the resolved number we use (None = unresolved)
    unit: str | None
    bbox: tuple[float, float, float, float] | None
    source: Source
    ocr_confidence: float | None

    @property
    def resolved(self) -> bool:
        return self.value is not None


# ---- printed value -> number ---------------------------------------------
_PRINTED = re.compile(
    r"^\s*(?:₹|rs\.?|inr|usd|eur|\$|€)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?)?\s*([^\d\s].*?)?\s*$", re.I)
_AMOUNT_IN_TEXT = re.compile(r"(?<!\w)\d[\d,]*(?:\.\d+)?(?:\s*(?:crores?|cr|lakhs?|lacs?)\b)?", re.I)


def _close(a: Decimal, b: Decimal) -> bool:
    """Equal up to float noise (3.01 Cr as a float is 30100000.000000004), nothing looser."""
    return abs(a - b) <= max(abs(b) * Decimal("1e-9"), Decimal("1e-9"))


def find_value_text(quote: str, value: Decimal) -> str | None:
    """The amount printed in `quote` that equals `value`, or None. Used to tie a number an
    agent extracted back to the text it came from."""
    for m in _AMOUNT_IN_TEXT.finditer(quote):
        printed = m.group(0).strip().rstrip(",")
        parsed = parse_number(printed)
        if parsed is not None and _close(parsed, value):
            return printed
    return None


def _same_number(printed: str, value: Decimal, unit: str | None) -> bool:
    m = _PRINTED.match(printed)
    if not m:
        return False
    number = parse_number(m.group(1) + (m.group(2) or ""))
    if number is None:
        return False
    printed_unit = (m.group(3) or "").strip() or None
    if unit and printed_unit and printed_unit != unit:
        try:
            a, label_a = to_base(float(number), printed_unit)
            b, label_b = to_base(float(value), unit)
        except IncompatibleUnits:
            return False
        return label_a == label_b and math.isclose(a, b, rel_tol=1e-9)
    return _close(number, value)


def verify(ev: Evidence, doc: ParsedDocument, *, min_ocr_confidence: float | None = None) -> VerifyResult:
    page = next((p for p in doc.pages if p.number == ev.page), None)
    if page is None:
        return VerifyResult.PAGE_MISSING
    # Step 1. Suspicious (hidden / injected) text is excluded from clean_text, so it can never be cited.
    if not token_in(ev.quote, page.clean_text):
        return VerifyResult.QUOTE_NOT_FOUND
    # Step 2.
    if ev.value_text:
        if not token_in(ev.value_text, ev.quote):
            return VerifyResult.VALUE_NOT_IN_QUOTE
        if ev.value is not None and not _same_number(ev.value_text, ev.value, ev.unit):
            return VerifyResult.VALUE_NOT_IN_QUOTE
    elif ev.value is not None:
        return VerifyResult.VALUE_NOT_IN_QUOTE          # a number with no printed text behind it
    threshold = get_settings().evidence_min_ocr_confidence if min_ocr_confidence is None else min_ocr_confidence
    if ev.source == "ocr" and ev.ocr_confidence is not None and ev.ocr_confidence < threshold:
        return VerifyResult.LOW_OCR
    return VerifyResult.VERIFIED
