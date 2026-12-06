"""Whole-submittal evidence for clauses that name a standard, a test or a purchaser witness (Submittal check).

A datasheet rarely labels these the way the spec does ("Type tested to IEC 60502-2", "Customer inspector may attend all
tests"), so a label match is the wrong tool. The rule here is the safe one: such a clause COMPLIES only when a line of
the submittal positively states the same standard (or accepts the witnessing). A different or superseded standard or a
refusal DEVIATES. Silence, a blanket "conforms to applicable standards" or "certificate to follow" is MISSING: a claim
that cannot be verified is never a pass. Pure functions over printed lines; nothing is guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from app.parsing.pdf import Line, ParsedDocument
from app.rules.checks.standard import norm_dashes
from app.rules.verdict import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, Verdict

STANDARD_ID = re.compile(
    r"\b((?:IEC|IEEE|EN|IS|BS|UL|ANSI|NEMA|NFPA|ISO|DIN|API|ASME|ASTM|CSA|VDE|JIS|GB|AS/NZS|NBC)[\s-]*[A-Z]{0,3}[\s-]*\d[\d.\-]*"
    r"(?:-\d+)?)(?:\s*[:(]\s*((?:19|20)\d{2})\b)?", re.I)
_EDITION_WORDS = re.compile(r"\b((?:19|20)\d{2})\s+edition\b|\bedition\s+((?:19|20)\d{2})\b", re.I)
_SUPERSEDED = re.compile(r"\b(withdrawn|superseded|obsolete|cancelled|replaced)\b", re.I)
_TO_FOLLOW = re.compile(r"\b(to follow|tba|tbd|will be (?:submitted|furnished|provided)|under finali[sz]ation|after order|later)\b", re.I)
_CLAIM = re.compile(r"\b(type[- ]?test\w*|test(?:ed)?|design(?:ed)?|manufactur\w+|compl\w+|conform\w*|accordance|certif\w+|approved)\b", re.I)
_BLANKET = re.compile(r"\b(applicable|relevant|all|international|latest)\b[^.;]{0,40}\bstandards?\b|"
                      r"\bstandards?\b[^.;]{0,20}\b(applicable|relevant)\b", re.I)
_CERT_WORD = re.compile(r"\b(certificate|certified|report)\b", re.I)
_HEDGE = re.compile(r"\bor\s+(?:an?\s+)?(?:approved\s+)?(?:equivalent|equal|similar|alternative)\b", re.I)
SUPERSEDED_AFTER_YEARS = 15

_WITNESS_LINE = re.compile(r"\b(witness\w*|inspector|inspection|attend\w*|present at)\b", re.I)
_NEG_WITNESS = re.compile(
    r"\b(no|not|without|never|nor)\b[^.;]{0,30}\b(witness\w*|attend\w*|inspect\w*)\b|\b(?:witness|inspect|attend)\w*\b[^.;]{0,30}\bnot\b[^.;]{0,15}"
    r"\b(offered|accepted|permitted|allowed|possible|provided)\b|\binternal\b[^.;]{0,40}\b(test|quality|department)\b|"
    r"\b(manufacturer|vendor)\b[^.;]{0,20}\bonly\b", re.I)
_POS_WITNESS = re.compile(
    r"\bwitness\w*\b[^.;]{0,40}\b(accept\w*|offer\w*|permit\w*|allow\w*|welcome\w*|agreed|included|possible)\b|"
    r"\b(accept\w*|offer\w*|permit\w*|allow\w*|agree\w*)\b[^.;]{0,40}\bwitness\w*|"
    r"\b(inspector|purchaser|customer|buyer|client|owner)\b[^.;]{0,40}\b(may|can|will|shall|is welcome to|are welcome to)?\s*"
    r"(attend|witness|inspect|be present)\w*|\bmay witness\b", re.I)


@dataclass(frozen=True)
class Found:
    verdict: Verdict
    line: Line | None


def base_standard(text: str) -> str:
    """'IEC 60502-2:1997' -> 'IEC60502-2' (organisation + number, spaces/dashes unified, edition dropped)."""
    m = STANDARD_ID.search(norm_dashes(text))
    return re.sub(r"[\s]+", "", m.group(1)).upper().rstrip(".-") if m else ""


def edition_year(text: str) -> int | None:
    t = norm_dashes(text)
    m = STANDARD_ID.search(t)
    if m and m.group(2):
        return int(m.group(2))
    w = _EDITION_WORDS.search(t)
    return int(w.group(1) or w.group(2)) if w else None


def _lines(sub: ParsedDocument) -> list[Line]:
    return list(sub.clean_lines())


def standard_found(required: str | None, certificate: bool, sub: ParsedDocument, today: date | None = None) -> Found:
    """Verdict for a clause that requires `required` (a standard id such as 'IEC 60502-2')."""
    year_now = (today or date.today()).year
    want = base_standard(required or "")
    lines = _lines(sub)
    named = [(ln, base_standard(ln.text)) for ln in lines if STANDARD_ID.search(norm_dashes(ln.text))]
    hits = [ln for ln, b in named if want and b == want]
    for ln in hits:
        if _TO_FOLLOW.search(ln.text):
            return Found(Verdict(MISSING, f"'{ln.text.strip()[:70]}': a certificate to follow is not provided (BR-31)"), ln)
    for ln in hits:
        if _HEDGE.search(ln.text):
            return Found(Verdict(NEEDS_REVIEW, f"'{ln.text.strip()[:70]}' offers the standard 'or equivalent': which one is met is not stated"), ln)
    for ln in hits:
        yr = edition_year(ln.text)
        if _SUPERSEDED.search(ln.text) or (yr is not None and year_now - yr >= SUPERSEDED_AFTER_YEARS):
            return Found(Verdict(DEVIATES, f"offers {want} edition {yr or 'withdrawn'}, a superseded edition"), ln)
    for ln in hits:
        if _CLAIM.search(ln.text):
            if certificate and not any(_CERT_WORD.search(x.text) for x in lines if _CLAIM.search(x.text)):
                return Found(Verdict(MISSING, "the standard is named but no certificate or test report is stated"), ln)
            return Found(Verdict(COMPLIES, f"states {want} with test or certificate evidence"), ln)
    other = next(((ln, b) for ln, b in named if _CLAIM.search(ln.text) and b and b != want), None)
    if other is not None:
        return Found(Verdict(DEVIATES, f"offers {other[1]}; the specification requires {want or 'a named standard'}"), other[0])
    blanket = next((ln for ln in lines if _BLANKET.search(ln.text) and _CLAIM.search(ln.text)), None)
    if blanket is not None:
        return Found(Verdict(MISSING, "only a blanket 'conforms to applicable standards' claim: the named standard is not verifiable"),
                     blanket)
    return Found(Verdict(MISSING, f"no line of the submittal states {want or 'the required standard'}"), None)


def witness_found(sub: ParsedDocument) -> Found:
    """Verdict for a clause that requires the purchaser to witness a test."""
    cands = [ln for ln in _lines(sub) if _WITNESS_LINE.search(ln.text)]
    for ln in cands:
        if _NEG_WITNESS.search(ln.text):
            return Found(Verdict(DEVIATES, "purchaser witnessing is refused or not offered"), ln)
    for ln in cands:
        if _POS_WITNESS.search(ln.text):
            return Found(Verdict(COMPLIES, "purchaser witnessing is accepted"), ln)
    return Found(Verdict(MISSING, "the submittal does not say whether the purchaser may witness the test"), None)
