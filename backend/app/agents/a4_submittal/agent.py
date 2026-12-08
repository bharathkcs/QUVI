"""A4 Submittal Check (spec section 9, A4).

Pipeline: extract requirements from the spec -> find each value in the
submittal (with a verified quote) -> rules engine decides every verdict ->
overall verdict (BR-30) -> schedule impact -> comment draft.

Extraction here is deterministic (regex + fuzzy label matching) behind the
`RequirementExtractor` / value-finder seams, so an LLM extractor can be
dropped in later without touching the verdict logic.
"""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz

from app.agents.a4_submittal.evidence import standard_found, witness_found
from app.agents.a4_submittal.datasheet import (NUMUNIT, UNITS, Candidate, Match, candidates, line_candidates, match,
                                               split_label_value, table_candidates, unreadable_pages)
from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.config import get_settings, load_yaml, scope_template
from app.parsing.pdf import Line, ParsedDocument
from app.rules.checks import CheckInput, run_check
from app.rules.checks.basis import parse_basis
from app.rules.checks.standard import norm_dashes
from app.rules.parameters import resolve
from app.rules.submittal_rules import (COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, NOT_ASSESSED, STATUSES, Verdict, decide,
                                       is_not_provided, overall)
from app.trust.citations import source_for_line

if TYPE_CHECKING:
    from app.llm.router import LLMResult

_STD = re.compile(r"\b((?:IEC|IEEE|EN|IS|BS|UL|ANSI|NEMA|NFPA|ISO|DIN|API|ASME|ASTM|CSA|VDE|JIS)[\s-]*[A-Z]*[\s-]*\d[\d.\-]*(?:-\d+)?)", re.I)
_IP = re.compile(r"\bIP\s?\d[\dX]\b", re.I)
_NUMUNIT = NUMUNIT
_COMMERCIAL = re.compile(r"\b(freight|delivery|deliver|spares?|spare parts|payment|warranty|guarantee|training|insurance|packing|"
                         r"transport|validity|lead time|price|prices|pricing|schedule|dates?|weeks?|terms|commissioning|erection|"
                         r"drawings?|documentation|documents?|submission|penalt(?:y|ies)|liquidated damages|taxes|gst|"
                         r"retention|advance|completion|programme|program)\b", re.I)
_SCOPE_PHRASE = re.compile(r"\b(?:in|by|within|of)\s+(?:the\s+)?(?:vendor|supplier|contractor|purchaser|owner|bidder|seller|buyer)"
                           r"(?:'?s)?\s+scope\b|\bby others\b|\bscope of (?:supply|work)\b", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(r"\b\d{1,2}\s+" + _MONTH + r"\s+\d{4}\b|\b" + _MONTH + r"\s+\d{1,2},?\s+\d{4}\b|\b\d{4}-\d{2}-\d{2}\b|"
                   r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", re.I)
_MODAL = re.compile(r"\b(shall|must|required?|to be|should|will|is|are|be)\b", re.I)
_OPTIONAL = re.compile(r"\b(preferred|preferably|desirable|optional|if available|where possible)\b", re.I)
_MODEL_TOKEN = re.compile(r"\b(?=[A-Z0-9/.\-]*\d)(?=[A-Z0-9/.\-]*[A-Z])[A-Z0-9][A-Z0-9/.\-]{3,}\b")
_NUMERIC_OPS = ("min", "max", "equals", "range")

ALIASES = {
    "Type-test certificate": ["type test", "type tested", "type-test"],
    "Factory acceptance test": ["fat", "factory acceptance"],
    "O&M manuals": ["o&m", "o and m manuals", "operation and maintenance"],
}


@dataclass
class Requirement:
    code: str
    parameter: str
    operator: str
    value: str | None
    unit: str | None
    mandatory: bool
    line: Line
    extra: dict[str, Any] = field(default_factory=dict)

    def spec_text(self) -> str:
        sym = {"min": "≥", "max": "≤", "equals": "=", "one_of_or_better": "", "equals_or_approved_equal": ""}.get(self.operator, "")
        base = f"{sym} {self.value}{(' ' + self.unit) if self.unit else ''}".strip()
        if self.operator == "one_of_or_better":
            base += " or better"
        if self.operator == "equals_or_approved_equal":
            base += " or approved equal" + (", certificate required" if self.extra.get("certificate") else "")
        if self.operator == "unassessed":
            raw: str = self.extra.get("raw", "")
            return raw
        if self.operator == "boolean":
            base = "in scope" + (", witnessed" if self.extra.get("witness") else "")
        if self.operator == "presence" and self.extra.get("parts"):
            base = " + ".join(f"{n} {k}" for k, n in self.extra["parts"].items())
        return base


# ----------------------------------------------------------------------------
# Requirement extraction from the spec
# ----------------------------------------------------------------------------
_REQ_LINE = re.compile(r"^(\d+\.\d+)\s+(.*)$")
_MIN_WORDS = re.compile(r"(minimum|min\b\.?|at least|not less than|>=|\u2265)", re.I)
_MINMAX = re.compile(
    r"(?<![A-Za-z])(minimum|min\b\.?|at least|not less than|maximum|max\b\.?|at most|not more than|not exceeding|>=|\u2265|<=|\u2264)"
    r"\s*(\d[\d,]*\.?\d*)\s*(" + UNITS + r")(?![A-Za-z])", re.I)

_NUM = r"[-+]?\d+(?:\.\d+)?"
_RANGE_REQ = re.compile(r"(?<![\w.])(" + _NUM + r")\s*(?:" + UNITS + r")?\s*(?:-|–|to)\s*(" + _NUM + r")\s*(" + UNITS + r")(?![A-Za-z])")
_BETWEEN = re.compile(r"\bbetween\s+(" + _NUM + r")\s*(?:" + UNITS + r")?\s+and\s+(" + _NUM + r")\s*(" + UNITS + r")(?![A-Za-z])", re.I)


def _is_heading(code: str, body: str) -> bool:
    """'1.0 General', 'Part 2 Technical Data': a title, not a clause."""
    text = body.strip()
    if ":" in text or re.search(r"\d", text) or text.endswith(".") or len(text.split()) > 4 or _MODAL.search(text):
        return False
    return code.endswith(".0") or all(w[:1].isupper() or not w[:1].isalpha() for w in text.split())


def _is_commercial(body: str) -> bool:
    """Commercial / scope clause (A3's job): a commercial word in the clause's subject (its label, or its first
    words), a scope phrase ('in vendor scope', 'by others') or a date. A commercial word deep inside a technical
    sentence does not make it commercial."""
    label, sep, _ = body.partition(":")
    subject = label if sep else " ".join(body.split()[:5])
    return bool(_COMMERCIAL.search(subject) or _SCOPE_PHRASE.search(body) or _DATE.search(body))


def _clause_label(body: str, value_start: int | None = None) -> str:
    """The parameter name of a clause: the text before ':', else the text before the value, without
    'The ... shall be' wording."""
    label, sep, _ = body.partition(":")
    if sep and label.strip():
        return label.strip()
    head = body[:value_start] if value_start is not None else body
    head = re.sub(r"\b(shall|must|should|will)\b.*$", "", head, flags=re.I)
    head = re.sub(r"^(the|all|each)\s+", "", head.strip(), flags=re.I).strip(" ,;-–=")
    return head or body[:60].strip()


_STANDARD_CLAUSE = re.compile(r"\b(type[- ]?test\w*|compl\w+|conform\w*|in accordance|accordance with|design(?:ed)? and manufactur\w+|"
                              r"tested (?:to|in accordance)|certificate)\b", re.I)


def _is_standard_clause(body: str, low: str) -> bool:
    """A clause that requires a type test, or compliance with a named standard (IEC 60502-2, NFPA 20, ISO 5801 ...)."""
    return "type test" in low or "type-test" in low or (_STD.search(body) is not None and _STANDARD_CLAUSE.search(body) is not None)


def _clause_requirement(code: str, body: str, ln: Line) -> Requirement | None:
    """One spec clause -> a requirement; None for a commercial / scope clause (A3's job)."""
    low = body.lower()
    mandatory = not _OPTIONAL.search(body)
    mm = _MINMAX.search(body)
    rg = _RANGE_REQ.search(body) or _BETWEEN.search(body)
    ips = {x.upper().replace(" ", "") for x in _IP.findall(body)}
    if mm:
        op = "min" if _MIN_WORDS.fullmatch(mm.group(1)) else "max"
        return Requirement(code, _clause_label(body, mm.start()), op, mm.group(2).replace(",", ""), mm.group(3), mandatory, ln)
    if rg and not _STD.search(body[max(0, rg.start() - 12):rg.end()]):
        return Requirement(code, _clause_label(body, rg.start()), "range",
                           f"{rg.group(1).lstrip('+')} to {rg.group(2).lstrip('+')}", rg.group(3), mandatory, ln)
    if len(ips) == 1 and (ip := _IP.search(body)) is not None:  # an IP code in a spec is a minimum (IEC 60529)
        return Requirement(code, _clause_label(body, ip.start()), "one_of_or_better", ip.group(0).upper().replace(" ", ""),
                           None, mandatory, ln)
    if _is_standard_clause(body, low):
        std = _STD.search(body)
        return Requirement(code, "Type-test certificate", "equals_or_approved_equal",
                           re.sub(r"\s+", " ", std.group(1)).strip() if std else None, None, True, ln,
                           {"certificate": "certificate" in low, "approved_equal": "approved equal" in low})
    if "factory acceptance" in low or re.search(r"\bfat\b", low):
        return Requirement(code, "Factory acceptance test", "boolean", None, None, True, ln, {"witness": "witness" in low})
    if "witness" in low:                                # "routine tests shall be witnessed by the purchaser"
        return Requirement(code, "Test witnessing", "boolean", None, None, True, ln, {"witness": True})
    if "o&m" in low:
        parts = {kind: int(n) for n, kind in re.findall(r"(\d+)\s+(hard|soft)", low)}
        return Requirement(code, "O&M manuals", "presence", None, None, True, ln, {"parts": parts})
    if _is_commercial(body):
        return None
    # technical, or prose the rules cannot read: never drop it silently (A4-01)
    return Requirement(code, _clause_label(body), "unassessed", None, None, mandatory, ln, {"raw": body})


def extract_requirements(spec: ParsedDocument) -> tuple[list[Requirement], list[Line]]:
    """Returns (requirements, scope_lines). Scope-only lines (delivery, freight, spares, dates) are handed to A3 instead
    of being checked against a submittal. A spec with no "x.y" clauses is read as a numbered fill-in form."""
    reqs: list[Requirement] = []
    scope: list[Line] = []
    clauses = [(m.group(1), m.group(2), ln) for ln in spec.clean_lines() if (m := _REQ_LINE.match(ln.text))]
    read = _clause_requirement
    if not clauses:
        from app.agents.a4_submittal.fill_in_form import form_items, form_requirement
        clauses, read = form_items(spec), form_requirement
    for code, body, ln in clauses:
        if read is _clause_requirement and _is_heading(code, body):
            continue
        req = read(code, body, ln)
        if req is None:
            scope.append(ln)
        else:
            reqs.append(req)
    return reqs, scope


# ----------------------------------------------------------------------------
# Finding the value in the submittal
# ----------------------------------------------------------------------------
def _label_of(text: str) -> tuple[str, str]:
    label, sep, value = text.partition(":")
    return (label.strip(), value.strip()) if sep else ("", text.strip())


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9& ]+", " ", s.lower()).strip()


def match_requirement(req: Requirement, cands: list[Candidate]) -> Match | None:
    """A4-03/A4-04: dictionary-first label match with a unit-dimension guard (see `datasheet.match`)."""
    return match(req.parameter, ALIASES.get(req.parameter, []), req.unit, req.operator in _NUMERIC_OPS, cands)


def find_submittal_line(req: Requirement, sub: ParsedDocument) -> tuple[Line, str] | None:
    """(line, value text) for this requirement, or None. Kept for A8; never returns a line whose label names a
    different dictionary parameter or whose unit dimension disagrees."""
    m = match_requirement(req, line_candidates(sub) + table_candidates(sub))
    return (m.candidate.line, m.candidate.value) if m else None


_UNIT_FIRST = re.compile(r"^\s*(" + UNITS + r")\s+(" + _NUM + r")\s*$")
_RANGE_VALUE = re.compile(r"(" + _NUM + r")\s*(?:" + UNITS + r")?\s*(?:-|–|to)\s*(" + _NUM + r")\s*(" + UNITS + r")(?![A-Za-z])")


def parse_value(req: Requirement, value_text: str) -> tuple[str | None, str | None]:
    """Pull (value, unit) out of the submittal text for this requirement."""
    if req.operator == "range":
        r = _RANGE_VALUE.search(value_text)
        if r:
            return f"{r.group(1)} to {r.group(2)}", r.group(3).lstrip("°")
    if req.operator in ("min", "max", "equals", "range"):
        m = _NUMUNIT.search(value_text)
        if m:
            return m.group(1).replace(",", ""), m.group(2).lstrip("°")
        r = _UNIT_FIRST.match(value_text)                  # a table with the Unit column before the value: "kV | 103.8"
        return (r.group(2).replace(",", ""), r.group(1).lstrip("°")) if r else (value_text, None)
    if req.operator == "one_of_or_better":
        m = _IP.search(value_text)
        return (m.group(0).upper().replace(" ", ""), None) if m else (value_text, None)
    if req.operator == "equals_or_approved_equal":
        m = _STD.search(norm_dashes(value_text))
        return (re.sub(r"\s+", " ", m.group(1)).strip() if m else value_text, None)
    return value_text, None


def _decide_special(req: Requirement, value_text: str) -> Verdict:
    low = value_text.lower()
    if req.operator == "equals_or_approved_equal":
        if req.extra.get("certificate") and is_not_provided(value_text):
            return Verdict(MISSING, "certificate 'to follow' counts as not provided (BR-31)")
        val, _ = parse_value(req, value_text)
        if _STD.search(value_text) is None:
            return Verdict(MISSING, "no standard stated")
        return decide("equals_or_approved_equal", req.value, None, val, None)
    if req.operator == "boolean":
        negated = re.search(r"\b(not included|excluded|not in (our )?scope|by others)\b", low)
        if is_not_provided(value_text) or negated or "included" not in low:
            return Verdict(MISSING if is_not_provided(value_text) else DEVIATES, "not stated as included")
        if req.extra.get("witness") and "witness" not in low:
            return Verdict(DEVIATES, "witnessing by purchaser not offered")
        return Verdict(COMPLIES, "included" + (" and purchaser may witness" if req.extra.get("witness") else ""))
    if req.operator == "presence":
        got = {}
        for n in re.findall(r"(\d+)\s+hard", low):
            got["hard"] = int(n)
        if "soft" in low:
            m = re.search(r"(\d+)\s+soft", low)
            got["soft"] = int(m.group(1)) if m else 1
        need = req.extra.get("parts", {})
        short = {k: (got.get(k, 0), n) for k, n in need.items() if got.get(k, 0) < n}
        if short:
            return Verdict(DEVIATES, "; ".join(f"{k}: {a} < {b}" for k, (a, b) in short.items()))
        return Verdict(COMPLIES, "; ".join(f"{k}: {got[k]} >= {n}" for k, n in need.items()))
    return Verdict(NEEDS_REVIEW, "unsupported requirement type")


# ----------------------------------------------------------------------------
# LLM path (spec 9 A4 steps 1, 2, 6; 11; 12). The model extracts and finds; the rules engine decides.
# ----------------------------------------------------------------------------
_SUPPORTED_OPS = {"min", "max", "equals", "one_of_or_better", "equals_or_approved_equal", "presence", "boolean"}


def _extra_for(op: str, text: str) -> dict[str, Any]:
    """The same qualifiers the rule extractor reads, taken from the verified spec line (never from the model)."""
    low = text.lower()
    if op == "equals_or_approved_equal":
        return {"certificate": "certificate" in low, "approved_equal": "approved equal" in low}
    if op == "boolean":
        return {"witness": "witness" in low}
    if op == "presence":
        return {"parts": {kind: int(n) for n, kind in re.findall(r"(\d+)\s+(hard|soft)", low)}}
    return {}


def llm_requirements(spec: ParsedDocument, run_id: str | None = None) -> tuple[list[Requirement] | None, list[LLMResult], list[str]]:
    """`a4.extract_requirements`. Each requirement is kept only if its quote is found on a clean spec line and its
    value is written on that line. Returns (requirements | None, llm_results, warnings)."""
    from app.llm import router
    from app.trust.grounding import locate, page_sources, source_page, verified_in
    from app.trust.numbers import numbers_in
    if not router.prompt_available("a4.extract_requirements"):
        return None, [], []
    res = router.try_complete("a4.extract_requirements", {}, sources=page_sources(spec), run_id=run_id)
    if res is None:
        return None, [], []
    out, warns = [], []
    for r in res.data.requirements:
        if r.operator not in _SUPPORTED_OPS:
            warns.append(f"Requirement {r.req_code}: operator '{r.operator}' is not supported by the rules engine; not checked automatically.")
            continue
        ln = locate(r.quote, spec, source_page(r.source_id))
        if ln is None:
            warns.append(f"Requirement {r.req_code}: quote not found in the spec; not used.")
            continue
        val = r.value
        if val is not None:
            if re.fullmatch(r"-?[\d,]*\.?\d+", val.strip()):
                ok = any(abs(float(val.replace(",", "")) - n) < 1e-6 for n in numbers_in(ln.text))
                val = val.replace(",", "").strip()
            else:
                ok = verified_in(val, ln.text)
            if not ok:
                warns.append(f"Requirement {r.req_code}: value '{val}' is not written in the clause; not used.")
                continue
        if r.operator == "one_of_or_better" and val:
            val = val.upper().replace(" ", "")
        unit = r.unit.lstrip("°") if r.unit else None
        mm = _MINMAX.search(ln.text)
        if unit and r.operator in ("min", "max") and mm:                     # unit as written on the line
            unit = mm.group(3)
        out.append(Requirement(r.req_code, r.parameter, r.operator, val, unit, r.mandatory, ln, _extra_for(r.operator, ln.text)))
    return (out or None), [res], warns


def _code_key(code: str) -> tuple[Any, ...]:
    try:
        return tuple(int(x) for x in code.split("."))
    except ValueError:
        return (10 ** 6,)


def requirements_for(spec: ParsedDocument, run_id: str | None = None) -> tuple[list[Requirement], list[LLMResult], list[str]]:
    """Requirements for A4 and A8: verified LLM requirements, plus any clause only the rules found.
    With no model this is exactly `extract_requirements`. Returns (requirements, llm_results, warnings)."""
    det, _ = extract_requirements(spec)
    llm, results, warns = llm_requirements(spec, run_id)
    if llm is None:
        return det, results, warns
    have = {r.code for r in llm}
    return sorted(llm + [r for r in det if r.code not in have], key=lambda r: _code_key(r.code)), results, warns


def llm_find_value(req: Requirement, sub: ParsedDocument, run_id: str | None = None) -> tuple[tuple[Line, str] | None, LLMResult | None]:
    """`a4.find_value` over the 5 submittal lines most similar to the requirement. Returns ((line, value_text) | None,
    llm_result | None). None means "use the rule finder" (model unavailable, not found, or quote not verified)."""
    from app.llm import router
    from app.llm.router import Source
    from app.trust.grounding import verified_in
    if not router.prompt_available("a4.find_value"):
        return None, None
    keys = [req.parameter] + ALIASES.get(req.parameter, [])
    top = sorted(sub.clean_lines(), key=lambda l: -max(fuzz.token_set_ratio(_norm(l.text), _norm(k)) for k in keys))[:5]
    if not top:
        return None, None
    srcs = [Source(f"L{i + 1}", ln.text, file=sub.filename, page=ln.page, lines=str(ln.n)) for i, ln in enumerate(top)]
    res = router.try_complete("a4.find_value", {"req_code": req.code, "parameter": req.parameter, "requirement": req.spec_text()},
                              sources=srcs, run_id=run_id)
    if res is None or not res.data.found or not res.data.quote:
        return None, res
    fv = res.data
    idx = int(fv.source_id[1:]) - 1 if fv.source_id and fv.source_id[1:].isdigit() else -1
    cands = ([top[idx]] if 0 <= idx < len(top) else []) + top
    line = next((ln for ln in cands if verified_in(fv.quote, ln.text)), None)
    if line is None or (fv.value and not verified_in(fv.value, line.text)):
        return None, res
    _, value_text = _label_of(line.text)
    return (line, value_text or line.text), res


def llm_comment_email(item_code: str | None, vendor: str | None, ov: str, comments: list[str],
                      run_id: str | None = None) -> tuple[dict[str, Any] | None, LLMResult | None]:
    """`a4.draft_comments` (0.3): cover email around the numbered comments. Rejected unless every comment is kept
    word for word and nothing new (model numbers, amounts, URLs) is added."""
    from app.llm import router
    from app.trust.fabrication import unsupported_tokens

    if not comments or not router.prompt_available("a4.draft_comments"):
        return None, None
    res = router.try_complete(
        "a4.draft_comments", {"item_code": item_code or "", "vendor": vendor or "", "overall": ov, "comments": comments}, run_id=run_id
    )
    if res is None:
        return None, None

    def ws(t: str) -> str:
        return re.sub(r"\s+", " ", t).strip()

    body = ws(res.data.body)
    from app.trust.grounding import gate_prose

    gate = gate_prose(
        res.data.body, list(comments) + [item_code or "", vendor or ""], "", purpose="a4.draft_comments", run_id=run_id
    )  # X-02: drops logged to llm_calls
    if gate.dropped or not all(ws(c) in body for c in comments) or unsupported_tokens(res.data.body, " ".join(comments) + f" {item_code} {vendor}"):
        return None, res
    return {"subject": res.data.subject, "body": res.data.body}, res


# ----------------------------------------------------------------------------
# Schedule impact
# ----------------------------------------------------------------------------
def resubmittal_days_p50(seed: int | None = None, n: int = 10000) -> int:
    s = get_settings()
    rng = np.random.default_rng(s.risk_random_seed if seed is None else seed)
    rev = load_yaml("risk.yaml")["vendor_revision_days"]
    vendor = rng.triangular(rev["min"], rev["mode"], rev["max"], n)
    review = rng.triangular(s.review_cycle_days_min, s.review_cycle_days_mode, s.review_cycle_days_max, n)
    return int(round(float(np.median(vendor + review))))


# ----------------------------------------------------------------------------
# One clause -> one status (A4-01, A4-03, A4-07, A4-08, A4-09, X-01)
# ----------------------------------------------------------------------------
_UNREAD_RULE = "NOT_ASSESSED: the rules could not read this clause; an engineer must check it"


def _positive_number(v: Any) -> float | None:
    """The number to value-check (X-01 step 2). `trust.text.parse_number` reads no sign, so negative values
    stay quote-checked only."""
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


def _source_id(book: SourceBook, src: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    sid = book.add(src)
    return sid, book.items[int(sid[1:]) - 1]


def _cite_offered(book: SourceBook, sub: ParsedDocument, cand: Candidate, number: float | None) -> tuple[str, dict[str, Any]]:
    """Cite the whole row / line; for a table row whose joined quote does not verify, cite the value cell."""
    src = source_for_line("", sub, cand.line, value=number)
    if not src["verified"] and cand.fallback_line is not None:
        alt = source_for_line("", sub, cand.fallback_line, value=number)
        if alt["verified"] or src["verify_status"] == "QUOTE_NOT_FOUND":
            src = alt
    return _source_id(book, src)


def _decide_value(req: Requirement, label: str, value_text: str) -> Verdict:
    verdict = _decide_raw(req, value_text)
    claim = run_check("equivalent", CheckInput(sub_text=value_text))  # A4-06: a claim, not a match
    if claim and verdict.verdict == COMPLIES:
        return claim
    if req.operator in _NUMERIC_OPS and verdict.verdict in (COMPLIES, DEVIATES):  # A4-09: same basis or not compared
        b = run_check("basis", CheckInput(spec_unit=req.unit, spec_text=_spec_body(req), sub_text=f"{label} {value_text}"))
        if b and (verdict.verdict == COMPLIES or "states no duration" not in b.rule):
            return b
    return verdict


def _decide_raw(req: Requirement, value_text: str) -> Verdict:
    if req.operator not in ("min", "max", "equals", "range", "one_of_or_better", "equals_or_approved_equal") or (
        req.operator == "equals_or_approved_equal" and req.extra.get("certificate")
    ):
        return _decide_special(req, value_text)
    if is_not_provided(value_text):
        return Verdict(MISSING, f"'{value_text}' counts as not provided (BR-31)")
    val, unit = parse_value(req, value_text)
    return decide(req.operator, req.value, req.unit, val, unit)


def _spec_body(req: Requirement) -> str:
    m = _REQ_LINE.match(req.line.text)
    return m.group(2) if m else req.line.text


def _blank_check(req: Requirement, spec_sid: str) -> dict[str, Any]:
    """Every field the clause matrix (F-04) reads, with nothing offered yet."""
    return {
        "req_code": req.code,
        "parameter": req.parameter,
        "parameter_id": (param.id if (param := resolve(req.parameter)) else None),
        "operator": req.operator,
        "mandatory": req.mandatory,
        "spec": req.spec_text(),
        "spec_value": req.value,
        "spec_unit": req.unit,
        "submittal": None,
        "offered_value": None,
        "offered_unit": None,
        "basis": {"spec": parse_basis(_spec_body(req)), "offered": None},
        "match": None,
        "source": None,
        "evidence": [],
        "spec_source_id": spec_sid,
        "submittal_source_id": None,
    }


def _find_candidate(req: Requirement, cands: list[Candidate], llm_hit: tuple[Line, str] | None) -> Match | None:
    if llm_hit is None:
        return match_requirement(req, cands)
    label, _ = split_label_value(llm_hit[0].text)
    return Match(Candidate(label, llm_hit[1], llm_hit[0]), "llm")


def _not_found_verdict(unreadable: list[int]) -> Verdict:
    if unreadable:  # A4-08: do not blame the vendor
        pages = ", ".join(str(p) for p in unreadable)
        return Verdict(NOT_ASSESSED, f"NOT_ASSESSED: value not found and the submittal has an unreadable page {pages}")
    return Verdict(MISSING, "value not found in submittal")


def _qualify_verdict(verdict: Verdict, found: Match) -> Verdict:
    """A weak match never passes on its own: an engineer confirms (A4-03)."""
    if found.candidate.ambiguous:
        return Verdict(
            NEEDS_REVIEW, f"AMBIGUOUS_TABLE_ROW: several values and no column header; rules say {verdict.verdict}: {verdict.rule}"
        )
    if found.kind == "qualifier":  # a qualifier changes the meaning
        return Verdict(NEEDS_REVIEW, f"{found.note}; rules say {verdict.verdict}: {verdict.rule}")
    if found.kind == "fuzzy":  # fuzzy is a fallback, never a pass
        return Verdict(NEEDS_REVIEW, f"FUZZY_LABEL_MATCH: {found.note}; rules say {verdict.verdict}: {verdict.rule}")
    return verdict


def _judge_offered(req: Requirement, row: dict[str, Any], found: Match, sub: ParsedDocument, book: SourceBook) -> tuple[Verdict, bool]:
    """Fill the row from the matched candidate and decide it. Returns (verdict, submittal citation verified)."""
    cand = found.candidate
    offered, unit = parse_value(req, cand.value)
    shown = cand.value
    if req.operator in ("min", "max", "equals") and unit is None and req.unit:
        # "40KW/50 KVA at 277/480v ... Stand-by Power Rating" + "per the factory:": the number sits in the label line
        lab = next((m for m in NUMUNIT.finditer(cand.label) if m.group(2).lower() == req.unit.lower()), None)
        if lab is not None:
            offered, unit = lab.group(1).replace(",", ""), lab.group(2)
            shown = f"{offered} {unit}"
    number = _positive_number(offered) if req.operator in ("min", "max", "equals") else None
    sub_sid, src = _cite_offered(book, sub, cand, number)
    row.update(
        {
            "submittal": cand.value,
            "offered_value": offered,
            "offered_unit": unit,
            "match": found.kind,
            "source": cand.source,
            "evidence": cand.cells,
            "basis": {**row["basis"], "offered": parse_basis(f"{cand.label} {cand.value}")},
        }
    )
    if src["verified"]:
        row["submittal_source_id"] = sub_sid
        return _qualify_verdict(_decide_value(req, cand.label, shown), found), True
    if src.get("verify_status") == "VALUE_NOT_IN_QUOTE":
        return Verdict(NEEDS_REVIEW, f"VALUE_NOT_IN_QUOTE: offered value {offered} is not printed in the quote"), False
    # never mark a value present without a quote
    row.update({"submittal": None, "offered_value": None, "offered_unit": None})
    return Verdict(MISSING, "value could not be verified against the page"), False


def _needs_whole_document_evidence(req: Requirement) -> bool:
    """Standard / type-test and witnessing clauses are judged on the whole submittal, never on a label match."""
    return req.operator == "equals_or_approved_equal" or (req.operator == "boolean" and bool(req.extra.get("witness")))


def _assess_by_evidence(req: Requirement, row: dict[str, Any], sub: ParsedDocument, book: SourceBook, unreadable: list[int],
                        spec_ok: bool) -> tuple[dict[str, Any], bool]:
    """Verdict from `evidence`: COMPLIES only on a positive statement; an unverifiable claim is MISSING, never a pass."""
    found = (witness_found(sub) if req.operator == "boolean"
             else standard_found(req.value, bool(req.extra.get("certificate")), sub))
    verdict, line, sub_ok = found.verdict, found.line, True
    if line is not None:
        sid, src = _source_id(book, source_for_line("", sub, line))
        sub_ok = bool(src["verified"])
        row.update({"submittal": line.text, "match": "evidence", "source": "text", "submittal_source_id": sid if sub_ok else None})
        if not sub_ok:
            verdict = Verdict(NEEDS_REVIEW, "the submittal line could not be verified against its page")
    elif verdict.verdict == MISSING and unreadable:
        verdict = _not_found_verdict(unreadable)
    if not spec_ok:
        verdict = Verdict(NEEDS_REVIEW, "spec requirement could not be verified against its page")
    return ({**row, "status": verdict.verdict, "verdict": NEEDS_REVIEW if verdict.verdict == NOT_ASSESSED else verdict.verdict,
             "rule": verdict.rule}, spec_ok and sub_ok)


def assess_clause(
    req: Requirement,
    spec: ParsedDocument,
    sub: ParsedDocument,
    cands: list[Candidate],
    book: SourceBook,
    unreadable: list[int],
    llm_hit: tuple[Line, str] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Returns (check row, citations verified). Status is one of COMPLIES / DEVIATES / MISSING / NOT_ASSESSED /
    NEEDS_REVIEW; `verdict` keeps the 4-value form (NOT_ASSESSED shows as NEEDS_REVIEW) for older readers."""
    spec_num = _positive_number(req.value) if req.operator in ("min", "max", "equals") else None
    spec_sid, spec_src = _source_id(book, source_for_line("", spec, req.line, value=spec_num))  # X-01 two-step
    spec_ok = spec_src["verified"]
    row = _blank_check(req, spec_sid)
    if req.operator == "unassessed":  # A4-01: counted, shown, routed
        return {**row, "status": NOT_ASSESSED, "verdict": NEEDS_REVIEW, "rule": _UNREAD_RULE}, spec_ok
    if _needs_whole_document_evidence(req):
        return _assess_by_evidence(req, row, sub, book, unreadable, spec_ok)
    found = _find_candidate(req, cands, llm_hit)
    sub_ok = True
    if found is None:
        verdict = _not_found_verdict(unreadable)
    else:
        verdict, sub_ok = _judge_offered(req, row, found, sub, book)
    if not spec_ok:
        verdict = Verdict(NEEDS_REVIEW, "spec requirement could not be verified against its page")
    status = verdict.verdict
    return ({**row, "status": status, "verdict": NEEDS_REVIEW if status == NOT_ASSESSED else status, "rule": verdict.rule}, spec_ok and sub_ok)


def _suspicious_warnings(docs: list[ParsedDocument]) -> list[str]:
    return [f"{d.filename} page {s['page']} contains suspicious text ({s['reason']}); ignored." for d in docs for s in d.suspicious]


def _load_requirements(spec: ParsedDocument, run_id: str, llm_on: bool) -> tuple[list[Requirement], list[Any], list[str]]:
    if llm_on:
        return requirements_for(spec, run_id)
    reqs, _scope = extract_requirements(spec)
    return reqs, [], []


def _assess_all(reqs: list[Requirement], spec: ParsedDocument, submittal: ParsedDocument, cands: list[Candidate], book: SourceBook,
                unreadable: list[int], run_id: str, llm_on: bool, llm_results: list[Any]) -> tuple[list[dict[str, Any]], list[bool]]:
    """One check row per requirement, plus whether its citations verified. Model results are appended to `llm_results`."""
    checks: list[dict[str, Any]] = []
    verified_flags: list[bool] = []
    for req in reqs:
        hit = None
        if llm_on and req.operator != "unassessed":
            hit, r = llm_find_value(req, submittal, run_id)
            llm_results += [r] if r else []
        row, ok = assess_clause(req, spec, submittal, cands, book, unreadable, hit)
        checks.append(row)
        verified_flags.append(ok)
    return checks, verified_flags


def _scope_gaps(spec: ParsedDocument, submittal: ParsedDocument, category: str) -> tuple[list[str], list[str]]:
    """Items the spec / submittal do not cover (checklist from scope_templates.yaml)."""
    tpl = scope_template(category)
    spec_text = " ".join(l.text.lower() for l in spec.clean_lines())
    not_in_spec = [p for p in tpl.get("typical_spec_parameters", []) if p.lower() not in spec_text]
    not_in_sub = []
    for f in tpl.get("required_submittal_fields", []):
        kw = re.split(r"[.(]", f["pattern"])[0].strip()
        lines = [l for l in submittal.clean_lines() if kw in l.text.lower()]
        if not any(_MODEL_TOKEN.search(l.text) for l in lines):
            not_in_sub.append(f["name"])
    return not_in_spec, not_in_sub


def _summary_text(counts: dict[str, int], ov: str, est_days: int) -> str:
    head = f"{counts[COMPLIES]} comply, {counts[DEVIATES]} deviate, {counts[MISSING]} missing"
    if ov == "REVISE_AND_RESUBMIT":
        return head + f": revise and resubmit. Resubmittal adds about {est_days // 7}-{(est_days + 6) // 7 + 1} weeks."
    return head + (": engineer review needed." if ov == "APPROVED_AS_NOTED" else ": approved.")


def _comment_lines(checks: list[dict[str, Any]], book: SourceBook) -> list[str]:
    comments: list[str] = []
    for c in checks:
        if c["verdict"] not in (DEVIATES, MISSING):
            continue
        s = book.items[int(c["spec_source_id"][1:]) - 1]
        where = (
            f"submittal p.{book.items[int(c['submittal_source_id'][1:]) - 1]['page']}"
            if c["submittal_source_id"]
            else "not found in submittal"
        )
        comments.append(
            f"{len(comments) + 1}. Clause {c['req_code']} ({c['parameter']}): spec requires {c['spec']}; "
            f"{'submitted ' + str(c['submittal']) if c['submittal'] else 'nothing verifiable submitted'} ({where}). "
            f"{c['verdict'].title()}. Please revise and resubmit. [spec p.{s['page']}]"
        )
    return comments


def _status_and_confidence(reqs: list[Requirement], counts: dict[str, int], verified_flags: list[bool],
                           llm_results: list[Any]) -> tuple[str, float, str | None]:
    frac = sum(verified_flags) / len(verified_flags) if verified_flags else 0.0
    conf = round(0.55 + 0.4 * frac, 2)  # uncalibrated heuristic until Phase 8 calibration
    if llm_results:  # 12.5: extraction by model, verdicts by rules
        from app.trust.confidence import raw_confidence

        conf = min(conf, round(raw_confidence(citations=frac, method="llm", completeness=1.0 if reqs else 0.0), 2))
    if not reqs:
        return "insufficient_data", 0.0, "No checkable requirements were found in the spec."
    if counts[NEEDS_REVIEW]:
        return "needs_human", min(conf, 0.79), "One or more verdicts need an engineer's judgement."
    if conf < get_settings().confidence_review:
        return "needs_human", conf, "Extraction confidence is low."
    return "ok", conf, None


def _result_dict(vendor: str | None, ov: str, counts: dict[str, int], checks: list[dict[str, Any]], est_days: int,
                 gaps: tuple[list[str], list[str]], comments: list[str], status_counts: dict[str, int],
                 unreadable: list[int]) -> dict[str, Any]:
    n_na = status_counts[NOT_ASSESSED]
    return {
        "vendor": vendor, "overall": ov, "counts": counts,
        "coverage": {"checked": len(checks) - n_na, "total": len(checks), "not_assessed": n_na},
        "checks": checks, "est_resubmittal_days_p50": est_days, "not_in_spec": gaps[0],
        "not_in_submittal": gaps[1], "comment_draft": comments, "status_counts": status_counts,
        "unreadable_pages": unreadable,
    }


def _add_comment_email(result: dict[str, Any], meta: RunMeta, llm_results: list[Any], item_code: str | None, vendor: str | None,
                       ov: str, comments: list[str], run_id: str) -> RunMeta:
    """Model cover email around the comments (kept off the verdicts); merges the model cost/tokens into the run meta."""
    from app.llm import router

    email, r = llm_comment_email(item_code, vendor, ov, comments, run_id)
    llm_results += [r] if r else []
    result["comment_email"] = email
    if not llm_results:
        return meta
    return RunMeta(**{**router.merge_meta(llm_results, meta.model_dump()), "latency_ms": meta.latency_ms})


def _vendor_of(submittal: ParsedDocument) -> str | None:
    for ln in submittal.clean_lines()[:3]:
        m = re.search(r"\s[-–]\s+([^-–]+)$", ln.text)
        if m:
            return m.group(1).strip()
    return None


class SubmittalAgent(BaseAgent):
    code, name, version = "A4", "submittal_check", "1.0.0"

    def run(
        self,
        spec: ParsedDocument,
        submittal: ParsedDocument,
        item_code: str | None = None,
        category: str = "switchgear",
        submittal_pdf: str | Path | bytes | None = None,
    ) -> Envelope:
        """`submittal_pdf` (optional): the submittal PDF itself, so datasheet tables are read with find_tables (A4-07)."""
        t0 = time.perf_counter()
        book = SourceBook()
        warnings = _suspicious_warnings([spec, submittal])
        run_id = self.new_run_id()
        from app.llm import router

        llm_on = router.prompt_available("a4.extract_requirements") or router.prompt_available("a4.find_value")
        reqs, llm_results, w = _load_requirements(spec, run_id, llm_on)
        warnings += w
        unreadable = unreadable_pages(submittal)
        cands = candidates(submittal, submittal_pdf)
        checks, verified_flags = _assess_all(reqs, spec, submittal, cands, book, unreadable, run_id, llm_on, llm_results)
        counts = {k: sum(c["verdict"] == k for c in checks) for k in (COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW)}
        status_counts = {k: sum(c["status"] == k for c in checks) for k in STATUSES}
        ov = overall([c["status"] for c in checks], [r.mandatory for r in reqs])
        not_in_spec, not_in_sub = _scope_gaps(spec, submittal, category)
        est_days = resubmittal_days_p50() if ov == "REVISE_AND_RESUBMIT" else 0
        comments = _comment_lines(checks, book)
        status, conf, handoff = _status_and_confidence(reqs, counts, verified_flags, llm_results)
        vendor = _vendor_of(submittal)
        result = _result_dict(vendor, ov, counts, checks, est_days, (not_in_spec, not_in_sub), comments, status_counts, unreadable)
        meta = RunMeta(latency_ms=int((time.perf_counter() - t0) * 1000))
        if llm_on:
            meta = _add_comment_email(result, meta, llm_results, item_code, vendor, ov, comments, run_id)
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=run_id,
            subject={"type": "submittal", "id": submittal.sha256[:16], "code": item_code, "filename": submittal.filename},
            status=status,
            summary=_summary_text(counts, ov, est_days),
            result=result,
            confidence=conf,
            confidence_band=band(conf),
            handoff_reason=handoff,
            sources=book.items,
            warnings=warnings,
            run_meta=meta,
        )
