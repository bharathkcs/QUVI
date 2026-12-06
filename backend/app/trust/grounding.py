"""Grounding helpers shared by the LLM paths of every agent (spec 12.1, 12.4).

- `page_sources` turns a parsed document into <source> blocks for the router. Only *clean* lines are used:
  text flagged as suspicious (hidden, tiny, addressed to AI) never enters an LLM context (BR-23).
- `locate` maps a quote returned by a model back to the exact document line (page, line, bbox) using the
  citation matcher; a quote that is not on a clean line of the document is not verified and returns None.
"""
from __future__ import annotations
from typing import Any

import re

from app.config import get_settings
from app.llm.router import Source
from app.parsing.pdf import Line, ParsedDocument
from app.trust.citations import match_score, normalise


def page_sources(doc: ParsedDocument, pages: list[int] | None = None, prefix: str = "P") -> list[Source]:
    out = []
    for p in doc.pages:
        if pages is not None and p.number not in pages:
            continue
        lines = [l for l in doc.clean_lines() if l.page == p.number]
        if not lines:
            continue
        out.append(Source(id=f"{prefix}{p.number}", text="\n".join(l.text for l in lines), file=doc.filename, page=p.number,
                          lines=f"{lines[0].n}-{lines[-1].n}"))
    return out


def source_page(source_id: str | None, prefix: str = "P") -> int | None:
    if source_id and source_id.startswith(prefix) and source_id[len(prefix):].isdigit():
        return int(source_id[len(prefix):])
    return None


def _candidates(doc: ParsedDocument) -> list[Line]:
    clean = doc.clean_lines(drop_boilerplate=False)
    out = list(doc.logical_lines()) + clean
    for a, b in zip(clean, clean[1:], strict=False):                     # a quote may wrap onto the next physical line
        if a.page == b.page:
            bb = (min(a.bbox[0], b.bbox[0]), a.bbox[1], max(a.bbox[2], b.bbox[2]), b.bbox[3])
            out.append(Line(a.page, a.n, f"{a.text} {b.text}", bb, n_end=b.n))
    return out


def locate(quote: str | None, doc: ParsedDocument, page: int | None = None) -> Line | None:
    """Best clean line (or pair of lines) containing `quote`, or None if it is not verifiable."""
    if not quote or not normalise(quote):
        return None
    thr = get_settings().citation_match_threshold
    best, best_key = None, None
    for ln in _candidates(doc):
        sc = match_score(quote, ln.text)
        if sc < thr:
            continue
        # prefer the stated page, then the tightest line (shortest text that still contains the quote)
        key = (sc, ln.page == page, ln.n_end is None, -len(ln.text))
        if best_key is None or key > best_key:
            best, best_key = ln, key
    return best


def verified_in(quote: str | None, text: str) -> bool:
    return bool(quote) and match_score(quote or "", text) >= get_settings().citation_match_threshold


_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_PCT = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s?%")


def new_figures(text: str, corpus: str) -> list[str]:
    """Dates (YYYY-MM-DD) and percentages in `text` that are not written in `corpus`. The numeric verifier checks
    numbers one by one, so a made-up date whose parts occur elsewhere would pass it; these are checked verbatim."""
    flat = corpus.replace(" %", "%")
    return [m.group(0) for rx in (_DATE, _PCT) for m in rx.finditer(text) if m.group(0).replace(" %", "%") not in flat]


# ============================================================================ X-02 claim types + grounding gate
# Every sentence written for the user is either a deterministic fact (it repeats computed fields) or an
# interpretation (no new numbers, names, dates or part numbers). `gate_prose` drops any sentence that names
# something not in `allowed_facts`, puts the deterministic template sentence in its place (once) and logs the
# drop to `llm_calls` (append-only).
import hashlib  # noqa: E402
import json  # noqa: E402
from collections.abc import Callable, Iterable, Mapping  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from datetime import date, datetime  # noqa: E402
from enum import Enum  # noqa: E402

from app.trust.text import normalise_text  # noqa: E402

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATES = re.compile(rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{4}}\b|\b\d{{1,2}}\s+{_MONTHS}\s+\d{{4}}\b|"
                    rf"\b{_MONTHS}\s+\d{{1,2}},?\s+\d{{4}}\b", re.I)
_PARTS = re.compile(r"\b(?=[A-Z0-9/\-]*\d)(?=[A-Z0-9/\-]*[A-Z])[A-Z0-9]+(?:[-/][A-Z0-9]+)+\b")
_VENDOR = re.compile(r"\bVendor [A-Z]\b")
_COMPANY = re.compile(r"\b[A-Z][\w&]*(?:\s+[A-Z][\w&]*){0,4}\s+(?:Pvt\.?\s+Ltd|Private\s+Limited|Ltd|Limited|Inc|Corp|LLP|GmbH)\b")
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")
_NUM_P = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.(\d+))?)\s*(crores?|cr|lakhs?|lac)?\b", re.I)
_MULT = {"cr": 1e7, "crore": 1e7, "crores": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5}


def _numbers_with_tolerance(text: str) -> list[tuple[float, float]]:
    """(value, tolerance): a printed number stands for anything that rounds to it, i.e. half a unit of its last
    printed digit ("4.00 Cr" = 4,00,00,000 +/- 50,000; "4.01 Cr" is not 4.00 Cr)."""
    out = []
    for m in _NUM_P.finditer(text):
        mult = _MULT[m.group(3).lower()] if m.group(3) else 1.0
        decimals = len(m.group(2) or "")
        out.append((float(m.group(1).replace(",", "")) * mult, 0.5 * 10 ** -decimals * mult if (decimals or mult > 1) else 1e-9))
    return out


class ClaimType(str, Enum):
    DETERMINISTIC_FACT = "deterministic_fact"
    INTERPRETATION = "interpretation"


@dataclass
class Claims:
    numbers: list[float] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)
    tolerances: list[float] = field(default_factory=list)       # per number: half a unit of its last printed digit

    def empty(self) -> bool:
        return not (self.numbers or self.dates or self.names or self.parts)


def extract_claims(text: str) -> Claims:
    """Numbers (money in lakh / crore resolved), dates, vendor / company names and part numbers in `text`.
    Digits inside a date or a part number are not counted again as loose numbers."""
    text = text or ""
    c = Claims()
    rest = text
    for rx, bucket in ((_DATES, c.dates), (_PARTS, c.parts), (_COMPANY, c.names), (_VENDOR, c.names)):
        for m in rx.finditer(rest):
            bucket.append(m.group(0).strip())
        rest = rx.sub(" ", rest)
    c.names = list(dict.fromkeys(c.names))
    pairs = _numbers_with_tolerance(rest)
    c.numbers, c.tolerances = [v for v, _ in pairs], [t for _, t in pairs]
    return c


def classify_sentence(sentence: str) -> ClaimType:
    return ClaimType.INTERPRETATION if extract_claims(sentence).empty() else ClaimType.DETERMINISTIC_FACT


def _norm_date(s: str) -> str:
    return normalise_text(s).replace(",", "")


@dataclass
class AllowedFacts:
    numbers: list[float] = field(default_factory=list)
    dates: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)
    parts: set[str] = field(default_factory=set)
    texts: list[str] = field(default_factory=list)

    @classmethod
    def from_values(cls, values: Mapping[str, Any] | Iterable[Any]) -> AllowedFacts:
        """Computed fields -> allowed facts. Numbers are used as is; strings are mined for every kind."""
        vals = list(values.values()) if isinstance(values, Mapping) else list(values)
        out = cls()
        stack = vals
        while stack:
            v = stack.pop()
            if v is None or isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                out.numbers.append(float(v))
            elif isinstance(v, (date, datetime)):
                out.dates.add(_norm_date(v.isoformat()[:10]))
            elif isinstance(v, Mapping):
                stack.extend(v.values())
            elif isinstance(v, (list, tuple, set)):
                stack.extend(v)
            else:
                s = str(v)
                out.texts.append(normalise_text(s))
                c = extract_claims(s)
                out.numbers += c.numbers
                out.dates |= {_norm_date(d) for d in c.dates}
                out.names |= {normalise_text(n) for n in c.names}
                out.parts |= {normalise_text(p) for p in c.parts}
        return out

    def _in_texts(self, s: str) -> bool:
        n = normalise_text(s)
        return any(n in t for t in self.texts)

    def unsupported(self, c: Claims) -> dict[str, Any]:
        bad = {
            "numbers": [n for n, tol in zip(c.numbers, c.tolerances or [1e-9] * len(c.numbers), strict=False)
                        if not any(abs(n - a) <= tol + 1e-9 * max(1.0, abs(a)) for a in self.numbers)],
            "dates": [d for d in c.dates if _norm_date(d) not in self.dates],
            "names": [n for n in c.names if normalise_text(n) not in self.names and not self._in_texts(n)],
            "parts": [p for p in c.parts if normalise_text(p) not in self.parts and not self._in_texts(p)],
        }
        return {k: v for k, v in bad.items() if v}


@dataclass
class GateResult:
    text: str
    kept: list[str] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    source: str = "model"                      # template | model | model_gated


def _log_drop(dropped: list[dict[str, Any]], text: str, purpose: str, run_id: str | None, db: Any) -> None:
    from app.models import LlmCall
    gate_purpose = f"grounding.gate:{purpose}"[:80]
    request_hash = hashlib.sha256(text.encode()).hexdigest()
    error = json.dumps({"dropped": dropped}, default=str)[:2000]
    row: dict[str, Any] = dict(run_id=run_id, purpose=gate_purpose, role="GATE", model="grounding-gate",
                               request_hash=request_hash, response_ok=False, error=error)
    if db is not None:
        db.add(LlmCall(**row))                 # append-only: a new row, never an update
        db.flush()
        return
    from app.llm import router as _router
    _router._record(run_id, gate_purpose, "GATE", "grounding-gate", "", 0.0, _router.Usage(), 0, 0.0,
                    request_hash, False, False, error)


def gate_prose(text: str, allowed_facts: AllowedFacts | Mapping[str, Any] | Iterable[Any], template: str = "", *, db: Any | None=None,
               purpose: str = "prose", run_id: str | None = None) -> GateResult:
    allowed = allowed_facts if isinstance(allowed_facts, AllowedFacts) else AllowedFacts.from_values(allowed_facts)
    out: list[str] = []
    kept, dropped = [], []
    template_used = False
    for sentence in (s.strip() for s in _SENT.split(text or "")):
        if not sentence:
            continue
        bad = allowed.unsupported(extract_claims(sentence))
        if not bad:
            kept.append(sentence)
            out.append(sentence)
            continue
        dropped.append({"sentence": sentence, "unsupported": bad})
        if template and not template_used:
            out.append(template)
            template_used = True
    if dropped:
        _log_drop(dropped, text or "", purpose, run_id, db)
    return GateResult(" ".join(out), kept, dropped, "model_gated" if dropped else "model")


def prose_or_template(
    generate: Callable[[], str | None],
    allowed_facts: AllowedFacts | Mapping[str, Any] | Iterable[Any],
    template: str,
    *,
    db: Any | None = None,
    purpose: str = "prose",
    run_id: str | None = None,
) -> GateResult:
    """LLM_MODE=off -> the template only (grounded by construction; the model is never asked).
    Otherwise the model prose goes through `gate_prose`; no prose -> the template."""
    from app.llm import router as _router

    if _router.mode() == "off":
        return GateResult(template, [template] if template else [], [], "template")
    text = generate()
    if not text or not text.strip():
        return GateResult(template, [template] if template else [], [], "template")
    res = gate_prose(text, allowed_facts, template, db=db, purpose=purpose, run_id=run_id)
    if not res.text.strip():
        res.text, res.source = template, "template"
    return res
