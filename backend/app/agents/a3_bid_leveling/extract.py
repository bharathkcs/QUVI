"""A3 rule extraction: one bid document -> `VendorBid` (prices, scope evidence, terms, tax basis, BOQ lines).

LLM seam: `extract_bid` is the deterministic extractor; the LLM path (`llm_path.py`) produces the same
`VendorBid` and is merged with this one. Every number is read from a printed line; nothing is computed here
except a total that no line labels (then `total_computed` is set and the total is routed to review).
"""
from __future__ import annotations
from typing import Any

import re
from datetime import date
from dataclasses import dataclass, field, replace

from app.parsing.pdf import Line, ParsedDocument
from app.rules.leveling_commercial import BoqLine, detect_tax_basis, parse_boq_line, total_mismatch
from app.rules.leveling_rules import (EXCLUSION, INCLUSION, MAX_DELIVERY_WEEKS, MIN_DELIVERY_WEEKS,  # noqa: F401 (re-export)
                                      classify_clause, delivery_plausible, detect_currencies, has_alternate, is_grand_total,
                                      is_not_total, is_subtotal_line, is_total_line, money_amounts, priced_amounts)

_NAME = re.compile(r"^(?:Quotation|Offer|Proposal|Quote|Bid)\s*[-–:]\s*(.+)$", re.I)
_VALIDITY = re.compile(r"(?:valid(?:ity)?(?:\s+for)?|firm for)\s*(\d+)\s*days|(?:valid|validity)[^.\d]{0,20}(\d+)\s*days", re.I)
_DELIVERY = re.compile(r"\b(?:delivery|despatch|dispatch|lead[- ]?time|shipment|ex-?works)\b[^.\d]{0,30}"
                       r"(\d+(?:\.\d+)?)\s*(weeks?|wks?|days?|months?)", re.I)
_ADVANCE = re.compile(r"(\d+)\s*%\s*advance", re.I)

# scope line code -> text cues. Order matters little; evidence is gathered per line.
_SCOPE_CUES = {
    "freight": re.compile(r"\b(freight|transport\w*|carriage|ex-?works|for site)\b", re.I),
    "testing_commissioning": re.compile(r"\b(commissioning|site testing)\b", re.I),
    "fat": re.compile(r"\b(factory acceptance|fat)\b", re.I),
    "spares": re.compile(r"\bspares?\b", re.I),
}


_TERMS_ONLY = frozenset({"warranty", "price_validity", "payment_terms", "delivery"})


@dataclass
class Evidence:
    """Scope evidence for one scope line of one bid (not the X-01 trust Evidence)."""
    kind: str                 # "incl" | "excl"
    amount: float | None
    line: Line
    implicit: bool = False


@dataclass
class VendorBid:
    doc: ParsedDocument
    name: str
    quoted_total: float | None = None
    total_line: Line | None = None
    delivery_weeks: int | None = None
    delivery_line: Line | None = None
    validity_days: int | None = None
    validity_line: Line | None = None
    warranty_months: float | None = None
    warranty_line: Line | None = None
    conditions: list[dict[str, Any]] = field(default_factory=list)
    scope: dict[str, list[Evidence]] = field(default_factory=dict)
    taxes_extra: Line | None = None
    llm_low_confidence: list[str] = field(default_factory=list)   # fields the self-consistency runs disagreed on
    currencies: set[str] = field(default_factory=set)             # currency codes seen on priced lines (A3-04)
    alternates: list[Line] = field(default_factory=list)          # alternate/optional offers: shown, never summed (A3-03)
    total_labelled: bool = True                                   # False when no line says it is the total (needs review)
    total_currency: str = "INR"
    currency_assumed: bool = False                                # a bare amount was read with a defaulted INR (review)
    total_computed: bool = False                                  # total = sum of BOQ lines (no printed total)
    total_mismatch: bool = False                                  # printed total != sum of its printed parts (> 0.5%)
    tax_basis: str = "unknown"                                    # incl_gst | excl_gst | unknown (A3-05)
    tax_rate: float | None = None
    tax_line: Line | None = None
    boq: list[tuple[BoqLine, Line]] = field(default_factory=list)  # priced line items (A3-06/07)
    disagreements: list[dict[str, Any]] = field(default_factory=list)       # A3-10: model vs rules, rules value kept

    @property
    def delivery_flagged(self) -> bool:
        """Stated delivery outside the plausible range: shown and flagged, no tie-break advantage."""
        return self.delivery_weeks is not None and not delivery_plausible(self.delivery_weeks)


_BARE_AMOUNT = re.compile(r"^\d[\d,' \u00a0\u202f]{2,}(?:[.,]\d{1,2})?$")
_HAS_FIGURE = re.compile(r"\d[\d,.]{3,}")    # a 4+ character figure: a data row, not a header cell
MAX_HEADER_CHARS = 160
MAX_LINE_CHARS = 2000      # attacker-controlled PDF text: longer lines are not pattern-matched (ReDoS guard)


def header_currency(text: str) -> str | None:
    """A header or title cell (short, no figures) that names exactly one currency code or symbol: that currency
    applies to the bare amounts printed below it in the table. Two currencies named: no single answer, None."""
    if len(text) > MAX_HEADER_CHARS or _HAS_FIGURE.search(text):
        return None
    found = detect_currencies(text, amount_required=False)
    return next(iter(found)) if len(found) == 1 else None


def _table_currencies(lines: list[Line]) -> list[str | None]:
    """Per line, the currency of the nearest header cell above it (its table); None before any such header."""
    out: list[str | None] = []
    cur: str | None = None
    for ln in lines:
        cur = header_currency(ln.text) or cur
        out.append(cur)
    return out


_TRAILING_AMOUNT = re.compile(r"^(?P<label>.*?\D)\s+(?P<amt>\d[\d,]{3,}(?:\.\d+)?)$")


def _mark_trailing_amount(ln: Line, currency: str) -> Line:
    """A total / sub-total line that ends in a bare amount (spreadsheet rows, tables with the currency only in the
    header) gets the table currency printed before the amount so it is read as a price."""
    m = _TRAILING_AMOUNT.match(ln.text.strip()) if len(ln.text) <= MAX_LINE_CHARS else None
    if m is None or priced_amounts(ln.text) or not (is_total_line(ln.text) or is_subtotal_line(ln.text)
                                                    or _TAX_LINE.search(ln.text)):
        return ln
    return Line(ln.page, ln.n, f"{m.group('label')} {currency} {m.group('amt')}", ln.bbox, n_end=ln.n_end,
                source=ln.source, ocr_confidence=ln.ocr_confidence, quote=ln.text)


_ODD_SPACES = re.compile("["+"\u00a0\u2000-\u200b\u202f\u205f\u3000"+"]")
_ODD_HYPHENS = re.compile("["+"\u2010\u2011\u2012\u2212"+"]")


def _normalise(ln: Line) -> Line:
    """Non-breaking / typographic spaces and hyphens read as plain ones, so label and tax patterns still match."""
    text = _ODD_HYPHENS.sub("-", _ODD_SPACES.sub(" ", ln.text))
    return ln if text == ln.text else replace(ln, text=text)


_PRICE_LABEL = re.compile(r"(?<!\w)(total|price|payable|gross|net|value|amount|sub[-\s]?total|gst|vat|tax|lump\s*sum)(?!\w)", re.I)
_AMOUNT_ONLY = re.compile(r"^(?:(?:INR|Rs\.?|₹|US\$|S\$|[$€£]|[A-Z]{3})\s*)?\d[\d,.'   ]*\d"
                          r"(?:\s*(?:lakhs?|lacs?|crores?|cr|million|mn))?$", re.I)


def _joins_next(ln: Line, nxt: Line | None) -> bool:
    """A price label alone in one table cell and its amount alone in the next cell (a table with one cell per line)."""
    if nxt is None or nxt.page != ln.page or priced_amounts(ln.text) or re.search(r"\d{4}", ln.text):
        return False
    if _BARE_AMOUNT.match(nxt.text.strip()):
        return is_total_line(ln.text) or is_subtotal_line(ln.text) or bool(_PRICE_LABEL.search(ln.text))
    return (bool(priced_amounts(nxt.text)) and _AMOUNT_ONLY.match(nxt.text.strip()) is not None
            and len(ln.text) <= MAX_HEADER_CHARS and bool(_PRICE_LABEL.search(ln.text)))


def bid_lines(doc: ParsedDocument) -> list[Line]:
    """Logical lines, with a total-label cell that has no amount joined to the bare amount cell printed on the
    next line (PDF tables whose cells come out one per line). A bare amount takes the currency named by its table's
    header cell (`header_currency`), else INR (flagged by `currency_was_assumed`)."""
    lines = [_normalise(ln) for ln in doc.logical_lines()]
    table_cur = _table_currencies(lines)
    out: list[Line] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        cur = table_cur[i] or "INR"
        if nxt is not None and _joins_next(ln, nxt):
            val = nxt.text.strip()
            joined = f"{ln.text.rstrip()} {val}" if priced_amounts(val) else f"{ln.text.rstrip()} {cur} {val}"
            out.append(Line(ln.page, ln.n, joined,
                            (ln.bbox[0], ln.bbox[1], max(ln.bbox[2], nxt.bbox[2]), nxt.bbox[3]), n_end=nxt.n,
                            source=ln.source, ocr_confidence=ln.ocr_confidence, quote="\n".join((ln.text.rstrip(), val))))
            i += 2
            continue
        out.append(_mark_trailing_amount(ln, cur))
        i += 1
    return out


def currency_was_assumed(doc: ParsedDocument) -> bool:
    """True when a bare amount was given a defaulted INR because no header cell above it names a currency."""
    lines = [_normalise(ln) for ln in doc.logical_lines()]
    table_cur = _table_currencies(lines)
    for i, ln in enumerate(lines):
        if table_cur[i] is not None:
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if (nxt is not None and _BARE_AMOUNT.match(nxt.text.strip()) and _joins_next(ln, nxt)) or _mark_trailing_amount(ln, "INR") is not ln:
            return True
    return False


_SUPERSEDE_WORDS = r"(?:supersede[sd]?|replaces|replacing|cancels|withdraws|in place of|in lieu of)"
_SUPERSEDE_KW = re.compile(rf"\b{_SUPERSEDE_WORDS}\b", re.I)
# keyword (<=10) + gap (<=200) + reference (<=61) fits in the window: each keyword costs O(window), never O(line).
SUPERSEDE_WINDOW = 300
_SUPERSEDES = re.compile(rf"\b{_SUPERSEDE_WORDS}\b[^\n]{{0,200}}?\b((?=[A-Z0-9/\-]{{0,60}}\d)[A-Z0-9][A-Z0-9/\-]{{5,60}})", re.I)
_DATE = re.compile(r"(?:\bDate:|\bdated)\s*(\d{4}-\d{2}-\d{2})", re.I)


def _doc_text(vb: VendorBid) -> str:
    return "\n".join(l.text[:MAX_LINE_CHARS] for l in vb.doc.clean_lines())


def _doc_date(text: str) -> str:
    """The document's ISO date, or '' when absent / not a real calendar date."""
    m = _DATE.search(text)
    if m is None:
        return ""
    try:
        return date.fromisoformat(m.group(1)).isoformat()
    except ValueError:
        return ""


def _superseded_refs(text: str) -> set[str]:
    """References named after a 'supersedes' keyword. The full pattern is evaluated only in a bounded window from
    each keyword (never across a newline), so total work is linear in the text however long a line is."""
    refs: set[str] = set()
    end = 0
    for kw in _SUPERSEDE_KW.finditer(text):
        if kw.start() < end:                           # inside the previous match: same as finditer semantics
            continue
        nl = text.find("\n", kw.start())
        stop = min(len(text) if nl < 0 else nl, kw.start() + SUPERSEDE_WINDOW)
        m = _SUPERSEDES.match(text, kw.start(), stop)
        if m:
            refs.add(m.group(1).rstrip(".,;"))
            end = m.end()
    return refs


def _mentions_ref(text: str, ref: str) -> bool:
    """The reference appears as a whole token ('Ref: Q/1', 'Our reference Q/1 dated ...', 'Quotation no. Q/1')."""
    return re.search(rf"(?<![A-Z0-9/\-]){re.escape(ref)}(?![A-Z0-9/\-])", text, re.I) is not None


def _explicit_drops(group: list[VendorBid], texts: dict[int, str], dates: dict[int, str], notes: list[str]) -> set[int]:
    """Documents a later-dated revision names by reference. Both dates must be valid and the revision later; the
    drop is recorded for buyer confirmation (vendor text is untrusted)."""
    drop: set[int] = set()
    for vb in group:
        for ref in _superseded_refs(texts[id(vb)]):
            for o in group:
                if o is vb or not _mentions_ref(texts[id(o)], ref):
                    continue
                if dates[id(vb)] and dates[id(o)] and dates[id(vb)] > dates[id(o)]:
                    drop.add(id(o))
                    notes.append(f"{vb.name}: {vb.doc.filename} says it supersedes {ref}; {o.doc.filename} was set aside. "
                                 "Buyer to confirm the revision is genuine.")
    return drop


def _undecided(vb_name: str, left: list[VendorBid], notes: list[str]) -> None:
    for vb in left:                                    # unique names so downstream per-vendor maps do not collide
        vb.name = f"{vb_name} [{vb.doc.filename}]"
    notes.append(f"{vb_name}: {len(left)} priced documents and none explicitly supersedes the others; all are shown "
                 "separately. Buyer review needed to confirm which one is live.")


def _content_key(vb: VendorBid) -> str:
    """The document's text without the lines that carry the vendor's name: two files with the same key are one offer."""
    key = canonical_vendor(vb.name)
    lines = [" ".join(l.text.lower().split()) for l in vb.doc.clean_lines() if key not in canonical_vendor(l.text)]
    return "\n".join(lines)


def _drop_resent_copies(name: str, priced: list[VendorBid], drop: set[int], notes: list[str]) -> list[VendorBid]:
    """A re-sent identical offer (same vendor and content, e.g. under a variant spelling of the company name) is one bid,
    not two: the first is kept and the others are set aside with a note. Different references or dates are different offers."""
    kept: list[VendorBid] = []
    for vb in priced:
        twin = next((k for k in kept if k.total_currency == vb.total_currency and k.quoted_total == vb.quoted_total
                     and _content_key(k) == _content_key(vb)), None)
        if twin is None:
            kept.append(vb)
            continue
        drop.add(id(vb))
        notes.append(f"{name}: {vb.doc.filename} repeats {twin.doc.filename}; treated as a re-sent copy and counted once.")
    return kept


def _resolve_group(name: str, group: list[VendorBid], notes: list[str]) -> set[int]:
    texts = {id(vb): _doc_text(vb) for vb in group}
    dates = {id(vb): _doc_date(texts[id(vb)]) for vb in group}
    drop = _explicit_drops(group, texts, dates, notes)
    left = [vb for vb in group if id(vb) not in drop]
    priced = [vb for vb in left if vb.quoted_total is not None]
    if priced:                                         # a document with no price (letter, annexure) never replaces a quote
        drop |= {id(vb) for vb in left if vb.quoted_total is None}
        if len(priced) < len(left):
            notes.append(f"{name}: unpriced follow-up documents were set aside; the priced quotation is leveled.")
    priced = _drop_resent_copies(name, priced, drop, notes)
    if len(priced) > 1:                                # dates alone never decide which quote is live
        _undecided(name, priced, notes)
    return drop


def drop_superseded(vbs: list[VendorBid]) -> tuple[list[VendorBid], list[str]]:
    """One live bid per vendor, never silently. Only an explicit "supersedes <ref>" in a later-dated document
    replaces the quotation with that reference; documents without a price never replace one. Several priced
    documents left after that (even with distinct dates) are all kept, shown separately and flagged for buyer
    review. Every drop is noted for buyer confirmation. Returns (kept, warnings)."""
    by_vendor: dict[str, list[VendorBid]] = {}
    for vb in vbs:
        by_vendor.setdefault(canonical_vendor(vb.name) or vb.name, []).append(vb)
    drop: set[int] = set()
    notes: list[str] = []
    for group in by_vendor.values():
        if len(group) > 1:
            drop |= _resolve_group(group[0].name, group, notes)
    return [vb for vb in vbs if id(vb) not in drop], notes


_LEGAL = re.compile(r"\b(pvt|private|ltd|limited|llc|llp|gmbh|ag|sa|inc|co|corp|corporation|fze|fzco|pte|plc|bv|nv|oy|ab|"
                    r"s\s*r\s*o|p)\b", re.I)
_COMPANY_SUFFIX = re.compile(r"\b(pvt\.?\s*ltd|private limited|ltd|limited|llc|llp|gmbh|ag|sa|inc|corp|corporation|fze|fzco|"
                             r"pte\.? ltd|plc|bv|nv|s\.?r\.?o|\(p\) ltd|co)\b\.?(\s*\(synthetic\))?$", re.I)
_NOT_A_NAME = re.compile(r"(_?synthetic test document|^dear\b|^ref\b|^our ref|^date\b|^gstin|^vat\b|^trade licen|^page \d|"
                         r"\b(offer|quotation|quote|proposal|tender|enquiry|rfq|price|bid|schedule|summary|terms|letter|"
                         r"specification|technical|commercial|revised|addendum|invoice)\b|\d{3,})", re.I)
_LABELLED = re.compile(r"^(?:from|vendor|bidder|supplier|company|offered by|submitted by)\s*[:\-]\s*(.+)$", re.I)
HEAD_LINES = 12
MAX_NAME_CHARS = 70


def canonical_vendor(name: str) -> str:
    """A vendor name reduced to what identifies the company: case, punctuation, legal suffixes and '(synthetic)' removed,
    so 'KAVERI WORKS PVT. LTD.' and 'Kaveri Works (P) Ltd' name the same vendor."""
    s = re.sub(r"\(synthetic\)|\[.*?\]", " ", name.lower())
    s = re.sub(r"\(p\)", " pvt ", s).replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(_LEGAL.sub(" ", s).split())


def vendor_name(doc: ParsedDocument) -> str:
    """'Quotation - X' / 'From: X' title lines first; else the company-looking line in the letterhead (a short line that
    ends in a legal suffix, or the first plain title-cased line before any reference/price line); else the file name."""
    head = [ln.text.strip() for ln in doc.clean_lines()[:HEAD_LINES]]
    for text in head:
        m = _NAME.match(text) or _LABELLED.match(text)
        if m:
            return m.group(1).strip()
    for text in head:
        if len(text) <= MAX_NAME_CHARS and _COMPANY_SUFFIX.search(text) and not re.search(r"\d{4}", text):
            return text
    for text in head:
        if 3 <= len(text) <= MAX_NAME_CHARS and not _NOT_A_NAME.search(text) and len(text.split()) >= 2 and text[0].isupper():
            return text
    return doc.filename


_WEEKS_PER = {"w": 1.0, "d": 1 / 7, "m": 52 / 12}


def _weeks(n: float, unit: str) -> int:
    """A stated delivery period in weeks (days and months converted, rounded to the nearest week)."""
    return round(n * _WEEKS_PER[unit[0].lower()])


def _terms(vb: VendorBid, ln: Line, cl: Any) -> None:
    text = ln.text
    if (m := _VALIDITY.search(text)):
        vb.validity_days, vb.validity_line = int(m.group(1) or m.group(2)), ln
    if (m := _DELIVERY.search(text)) and cl.category in ("delivery", "freight", "price_validity", "payment_terms"):
        # vendor-stated; an implausible value is kept and flagged (`delivery_flagged`), never silently dropped
        vb.delivery_weeks, vb.delivery_line = _weeks(float(m.group(1)), m.group(2)), ln
    if re.search(r"\bwarranty\b", text, re.I):
        nums = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*months?", text, re.I)] + \
               [float(n) * 12 for n in re.findall(r"(\d+(?:\.\d+)?)\s*years?", text, re.I)]
        if nums:
            vb.warranty_months, vb.warranty_line = min(nums), ln      # conservative: the shorter limb
    if cl.category == "taxes" and cl.clause_type == EXCLUSION:
        vb.taxes_extra = ln
    if cl.category == "payment_terms":
        m = _ADVANCE.search(text)
        vb.conditions.append({"category": "payment_terms", "line": ln, "text": f"{m.group(1)}% advance" if m else ln.text})
    if cl.category == "price_escalation" and cl.clause_type != INCLUSION:
        vb.conditions.append({"category": "price_escalation", "line": ln,
                              "text": "price variation clause (IEEMA)" if "ieema" in text.lower() else ln.text})


def _scope(vb: VendorBid, ln: Line, cl: Any, amts: list[float]) -> None:
    text = ln.text
    if cl.category in _TERMS_ONLY:                      # "Warranty ... from commissioning" is a term, not scope evidence
        return
    for code, rx in _SCOPE_CUES.items():               # a single line may speak about several scope lines
        if not rx.search(text) and cl.category != code:  # the clause category is a cue too ("delivery to site", "commission")
            continue
        if code == "freight" and re.search(r"\b(ex-?works)\b", text, re.I) and cl.clause_type == EXCLUSION and not amts:
            vb.scope.setdefault(code, []).append(Evidence("excl", None, ln, implicit=True))
        elif cl.clause_type == EXCLUSION or re.search(r"\bnot in (our|vendor'?s?) scope\b|charged separately", text, re.I):
            vb.scope.setdefault(code, []).append(Evidence("excl", amts[0] if amts else None, ln))
        elif cl.clause_type == INCLUSION or re.search(r"\bincluded|inclusive", text, re.I):
            vb.scope.setdefault(code, []).append(Evidence("incl", None, ln))


def _tax(vb: VendorBid, ln: Line, bases: list[tuple[str, float | None, Line, bool]]) -> None:
    basis, rate = detect_tax_basis(ln.text)
    if basis:
        bases.append((basis, rate, ln, is_total_line(ln.text)))


def _settle_tax(vb: VendorBid, bases: list[tuple[str, float | None, Line, bool]]) -> None:
    """The basis printed on the total line wins; otherwise all statements must agree, else it stays unknown."""
    if not bases:
        return
    on_total = [b for b in bases if b[3]]
    pick = on_total or bases
    kinds = {b[0] for b in pick}
    if len(kinds) == 1:
        vb.tax_basis = pick[0][0]
        vb.tax_rate = next((b[1] for b in pick if b[1] is not None), next((b[1] for b in bases if b[1] is not None), None))
        vb.tax_line = pick[0][2]


_BASIS_WORD = re.compile(r"\b(ex-?works|for site|fob|cif|cip|dap|ddp|exw)\b(?:\s+(?:value|price|basis))?", re.I)
_SEPARATE = re.compile(r"charged separately|can be offered|\bextra\b|\bexcluded\b|not included", re.I)


def _price_candidate(text: str, cl: Any, priced: list[Any]) -> bool:
    if not priced or has_alternate(text):
        return False
    if cl.category == "taxes" and is_total_line(text):     # "Total INR X (excl. GST)" is still the total
        return True
    if is_total_line(text) and _BASIS_WORD.search(text) and not _SEPARATE.search(_BASIS_WORD.sub(" ", text)):
        return True                                         # "Total contract price, ex-works value: EUR X" names a price basis
    return cl.clause_type != EXCLUSION and not re.search(r"charged separately|can be offered|\bextra\b", re.sub(
        r"\b(at|with) no extra (cost|charge)\b", "", text, flags=re.I), re.I)


def _settle_total(vb: VendorBid, cands: list[tuple[float, str, Line]]) -> None:
    labelled = [c for c in cands if is_total_line(c[2].text)]
    if not labelled:                                       # "Sub-total before tax" as the only and largest figure is the price
        subs = [c for c in cands if is_subtotal_line(c[2].text)]
        if len(subs) == 1 and subs[0][0] >= max(c[0] for c in cands):
            labelled = subs
    if labelled:                                           # A3-02: the total comes from a line that says it is the total
        pool = [c for c in labelled if is_grand_total(c[2].text)] or labelled
        best = max(pool, key=lambda t: t[0])
    else:
        vb.total_labelled = False
        plain = [c for c in cands if not is_not_total(c[2].text)]
        if len(plain) != 1 and vb.boq:                     # no printed total: the sum of the line items, marked computed
            vb.quoted_total, vb.total_line, vb.total_computed = sum(b.amount for b, _ in vb.boq), None, True
            vb.total_currency = "INR"
            return
        best = max(plain or cands, key=lambda t: t[0])
    vb.quoted_total, vb.total_currency, vb.total_line = best[0], best[1], best[2]
    subs = [c for c in cands if is_subtotal_line(c[2].text)]
    boq_lines = {id(ln) for _, ln in vb.boq}
    if subs:
        parts = [c[0] for c in cands if c is not best and not is_total_line(c[2].text) and id(c[2]) not in boq_lines
                 and (is_subtotal_line(c[2].text) or not is_not_total(c[2].text))]
    else:
        parts = [b.amount for b, _ in vb.boq]
    vb.total_mismatch = total_mismatch(vb.quoted_total, parts)


_TAX_LINE = re.compile(r"(?<!\w)(gst|igst|vat|tax(?:es)?)(?!\w)[^\n]{0,30}?\d+(?:\.\d+)?\s*%", re.I)
TAX_ARITHMETIC_TOLERANCE = 0.0005


def _infer_tax_from_arithmetic(vb: VendorBid, amounts: list[tuple[float, Line]]) -> None:
    """No line says whether the total includes tax, but a printed tax amount plus another printed amount equals the
    total (net + GST = gross): the total includes tax. Pure arithmetic on printed lines; never a guess."""
    total = vb.quoted_total
    if total is None or vb.total_computed or (vb.tax_basis != "unknown" and vb.tax_line is vb.total_line):
        return                                          # the total line itself states its basis: nothing to infer
    tol = max(2.0, total * TAX_ARITHMETIC_TOLERANCE)
    for tax, tln in amounts:
        if not _TAX_LINE.search(tln.text) or is_total_line(tln.text) or abs(tax - total) <= tol:
            continue
        net = next((n for n, nln in amounts if nln is not tln and n > tax and abs(n + tax - total) <= tol), None)
        if net:
            vb.tax_basis, vb.tax_rate, vb.tax_line = "incl_gst", round(tax / net, 4), tln
            return


def extract_bid(doc: ParsedDocument, spec_warranty_months: float | None) -> VendorBid:
    """LLM seam: replace with schema-validated LLM extraction later; the rest of A3 is unchanged."""
    vb = VendorBid(doc, vendor_name(doc))
    vb.currency_assumed = currency_was_assumed(doc)
    cands: list[tuple[float, str, Line]] = []               # (amount, currency, line)
    amounts: list[tuple[float, Line]] = []                  # every priced line (tax arithmetic check)
    bases: list[tuple[str, float | None, Line, bool]] = []
    for ln in bid_lines(doc):
        text = ln.text
        vb.currencies |= detect_currencies(text)
        priced = priced_amounts(text)
        if priced and not has_alternate(text):
            amounts.append((max(p[0] for p in priced), ln))
        if has_alternate(text) and priced:
            vb.alternates.append(ln)
        cl = classify_clause(text, spec_warranty_months)
        amts = money_amounts(text)
        _terms(vb, ln, cl)
        _scope(vb, ln, cl, amts)
        _tax(vb, ln, bases)
        if (b := parse_boq_line(text)) is not None:
            vb.boq.append((b, ln))
        if _price_candidate(text, cl, priced):
            amount, cur = max(priced, key=lambda p: p[0])
            cands.append((amount, cur, ln))
    _settle_tax(vb, bases)
    if cands or vb.boq:
        _settle_total(vb, cands)
    _infer_tax_from_arithmetic(vb, amounts)
    return vb
