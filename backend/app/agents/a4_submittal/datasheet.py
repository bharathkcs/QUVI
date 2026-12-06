"""Reading the submittal / datasheet for A4: label-value candidates from text lines and table cells, page
readability, and dictionary-first label matching.

- A4-03  labels are matched on the parameter dictionary (`rules/parameters.yaml`); the unit dimension must
         agree (kV is never kA); fuzzy matching is only a fallback and its result goes to an engineer.
- A4-04  whole-token matching through `app.trust.text` (via `rules.parameters.label_key` / `token_pattern`).
- A4-07  table rows: pymupdf `page.find_tables()` when the PDF itself is available, otherwise rows rebuilt
         from line geometry. Every cell becomes evidence with `source="table"` and its bbox.
- A4-08  pages with almost no text are reported, so a value on them is NOT_ASSESSED, not MISSING.
"""
from __future__ import annotations
from typing import Any

import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from rapidfuzz import fuzz

from app.parsing.pdf import Line, ParsedDocument
from app.rules.parameters import (_ALWAYS_EQUIVALENT, alias_prefix, also_named, dimension_agrees, label_key, label_qualifiers,
                                  qualifier_difference, qualifier_words, resolve, unit_fits)
from app.rules.submittal_rules import is_not_provided

MIN_PAGE_CHARS = 20               # A4-08: a page with less readable text than this is "unreadable"
FUZZY_MIN = 85                    # token_set_ratio floor for the fuzzy fallback (result is NEEDS_REVIEW)
ROW_TOLERANCE_PT = 3.0            # lines whose vertical centres are this close form one table row
HEADER_SEARCH_ROWS = 3            # rows scanned for a header; only single-cell title rows may precede it

UNITS = (r"m[³3]/h|m[³3]/s|[Ll]/min|[Ll]/s|mm[²2]|cm[²2]|m[²2]|bar|kPa|MPa|Pa|psi|cm|km|hp|TR|mA|mV|kV|KV|V|kA|KA|A|kVA|KVA|MVA|kW|KW|MW|"
         r"kWh|W|K|mm|m|in|"
         r"years?|yrs?|months?|°?C|°?F|kg|t|"
         r"dB\(A\)|dBA|%|kHz|Hz|minutes?|mins?|hours?|hrs?|h|s")
NUMUNIT = re.compile(r"(-?\d[\d,]*\.?\d*)\s*(" + UNITS + r")(?![A-Za-z])")
_IP = re.compile(r"\bIP\s?\d[\dX]\b", re.I)
_STD = re.compile(r"\b(?:IEC|IEEE|EN|IS|BS|UL|ANSI|NEMA)[\s-]*[A-Z]*[\s-]*\d", re.I)
_FIRST_VALUE = re.compile(r"(?<![A-Za-z])[-+]?\d|\bIP\s?\d", re.I)
_HEADER_OFFERED = re.compile(r"\b(offer\w*|guarantee\w*|propos\w*|vendor|bidder|supplier|submitted|actual|value|data|rating)\b", re.I)
_HEADER_REQUIRED = re.compile(r"\b(requir\w*|specif\w*|spec|purchaser|employer|owner|client)\b", re.I)
_HEADER_UNIT = re.compile(r"^\W*(units?|uom)\W*$", re.I)
_BARE_NUMBER = re.compile(r"^[-+]?\d[\d,]*\.?\d*$")
_NO_UNIT = {"", "-", "–", "—", "n/a", "na", "nil"}
_HEADER_LABEL = re.compile(r"\b(parameter|description|item|characteristic|particulars?|feature)\b", re.I)
# Words that may sit next to an alias in a datasheet label without changing what is measured.
_FILLER = {"of", "the", "a", "an", "rated", "rating", "value", "class", "nominal", "at", "for", "max", "min", "maximum",
           "minimum", "guaranteed", "offered", "declared", "and", "in", "per", "iec", "ieee", "is", "as"}


@dataclass
class Candidate:
    label: str
    value: str
    line: Line                     # what to cite (a single line, or a synthetic line spanning a table row)
    source: str = "text"           # "text" | "table"
    cells: list[dict[str, Any]] = field(default_factory=list)
    fallback_line: Line | None = None   # value cell alone, cited if the whole-row quote does not verify
    ambiguous: bool = False        # several values and no header saying which one is offered


@dataclass
class Match:
    candidate: Candidate
    kind: str                      # "dictionary" | "exact" | "fuzzy" | "qualifier"
    note: str = ""


# ---------------------------------------------------------------- label / value split
_LEADER = re.compile(r"\s*(?:\.{3,}|_{3,}|·{3,}|…+)\s*")


def split_label_value(text: str) -> tuple[str, str]:
    """'Rated voltage: 12 kV' / 'Rated voltage 12 kV' / 'Rated voltage = 12 kV' -> ('Rated voltage', '12 kV').
    A line with no separator and no value is split on a known dictionary alias at its start, if any."""
    leader = _LEADER.split(text, maxsplit=1)                      # "Rated voltage ........ 12 kV" (dot leaders)
    if len(leader) == 2 and leader[0].strip() and leader[1].strip():
        return leader[0].strip(), leader[1].strip()
    label, sep, value = text.partition(":")
    if sep and label.strip():
        return label.strip(), value.strip()
    m = re.match(r"^\s*([A-Za-z][^=]*?)\s*=\s*(.+)$", text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    v = _FIRST_VALUE.search(text)
    if v and v.start() > 0:
        lab = text[:v.start()].strip(" -–\t")
        if re.search(r"[A-Za-z]", lab):
            return lab, text[v.start():].strip()
    pre = alias_prefix(text)
    if pre and pre[1]:
        n = len(pre[0].split())
        words = text.split()
        return " ".join(words[:n]), " ".join(words[n:]).strip(" -–:")
    return "", text.strip()


def value_unit(value_text: str) -> str | None:
    m = NUMUNIT.search(value_text or "")
    return m.group(2).lstrip("°") if m else None


def _distinct_values(text: str) -> int:
    return len({(m.group(1).replace(",", ""), m.group(2)) for m in NUMUNIT.finditer(text)})


# ---------------------------------------------------------------- pages
def _content_lines(doc: ParsedDocument) -> dict[int, list[Line]]:
    """Clean lines per page, without running headers (a line repeated on every page of a 2+ page document)."""
    pages = {p.number: [ln for ln in p.lines if not ln.suspicious] for p in doc.pages}
    if len(pages) > 1:
        texts = [{ln.text.strip() for ln in lines} for lines in pages.values()]
        running = set.intersection(*texts) if texts else set()
        pages = {n: [ln for ln in lines if ln.text.strip() not in running] for n, lines in pages.items()}
    return pages


def unreadable_pages(doc: ParsedDocument) -> list[int]:
    """A4-08: pages whose readable text is under MIN_PAGE_CHARS (blank, failed OCR, image only)."""
    out = []
    for n, lines in _content_lines(doc).items():
        if len(re.sub(r"\s+", " ", " ".join(ln.text for ln in lines)).strip()) < MIN_PAGE_CHARS:
            out.append(n)
    return sorted(out)


# ---------------------------------------------------------------- candidates
def line_candidates(doc: ParsedDocument) -> list[Candidate]:
    out = []
    for ln in doc.clean_lines():
        label, value = split_label_value(ln.text)
        if label and value:
            out.append(Candidate(label, value, ln, "text", [_cell(ln.text, ln.bbox, ln.page, "row")]))
    return out


def _cell(text: str, bbox: Any, page: int, role: str) -> dict[str, Any]:
    return {"source": "table" if role in ("label", "value") else "text", "page": page, "text": text,
            "bbox": [round(float(v), 1) for v in bbox] if bbox else None, "role": role}


def _union(bboxes: Any) -> tuple[float, float, float, float]:
    bb = [b for b in bboxes if b]
    return (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb))


def _header_columns(header: list[str]) -> tuple[int, int | None, int | None] | None:
    """(label column, offered column, unit column) when `header` looks like a table header row."""
    if len(header) < 2 or not any(_HEADER_LABEL.search(h or "") or _HEADER_OFFERED.search(h or "") for h in header):
        return None
    if any(NUMUNIT.search(h or "") or _IP.search(h or "") or _BARE_NUMBER.match((h or "").strip()) for h in header):
        return None                                   # a cell holding a value: a data row ("Ambient temperature rating | 35.2")
    offered = [i for i, h in enumerate(header) if i > 0 and _HEADER_OFFERED.search(h or "") and not _HEADER_REQUIRED.search(h or "")]
    unit = next((i for i, h in enumerate(header) if i > 0 and _HEADER_UNIT.match(h or "")), None)
    return 0, (offered[-1] if offered else None), unit


def _row_candidate(page: int, cells: list[tuple[str, tuple[Any, ...] | None, Line | None]], offered_col: int | None,
                   unit_col: int | None = None) -> Candidate | None:
    """cells: [(text, bbox, line)] in column order. `unit_col`: a separate Unit column, appended to a bare number."""
    cells = [(t.strip(), b, ln) for t, b, ln in cells]
    if len(cells) < 2 or not cells[0][0] or not re.search(r"[A-Za-z]", cells[0][0]):
        return None
    label = cells[0][0]
    if offered_col is not None and offered_col < len(cells):
        values = [cells[offered_col]]
    else:
        values = [c for c in cells[1:] if c[0]]
    value = " ".join(t for t, _, _ in values).strip()
    if not value:
        return None
    if unit_col is not None and unit_col < len(cells) and offered_col is not None and not NUMUNIT.search(value):
        unit_text = cells[unit_col][0]
        if unit_text.lower() not in _NO_UNIT and _BARE_NUMBER.match(value):
            values = [(f"{value} {unit_text}", values[0][1], values[0][2])]
            value = values[0][0]
    lines = [ln for _, _, ln in [cells[0], *values] if ln is not None]
    bbox = _union([b for _, b, _ in [cells[0], *values]])
    quote = " ".join([label, value])
    first = min(lines, key=lambda ln: ln.n) if lines else None
    last = max(lines, key=lambda ln: ln.n_end or ln.n) if lines else None
    row_line = Line(page, first.n if first else 0, quote, bbox, None, (last.n_end or last.n) if last else None)
    val_line = next((ln for _, _, ln in values if ln is not None), None)
    ev = [_cell(label, cells[0][1], page, "label")] + [_cell(t, b, page, "value") for t, b, _ in values]
    return Candidate(label, value, row_line, "table", ev, val_line,
                     ambiguous=offered_col is None and _distinct_values(value) > 1)


def _rows_from_geometry(lines: list[Line]) -> list[list[Line]]:
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda l: ((l.bbox[1] + l.bbox[3]) / 2, l.bbox[0])):
        mid = (ln.bbox[1] + ln.bbox[3]) / 2
        if rows and abs(mid - (rows[-1][0].bbox[1] + rows[-1][0].bbox[3]) / 2) <= ROW_TOLERANCE_PT:
            rows[-1].append(ln)
        else:
            rows.append([ln])
    return [sorted(r, key=lambda l: l.bbox[0]) for r in rows]


def _column_of(bbox: Any, header_boxes: list[tuple[Any, ...]]) -> int:
    """Index of the header cell that overlaps `bbox` most horizontally (nearest by centre if none overlaps)."""
    def overlap(h: Any) -> Any:
        return min(bbox[2], h[2]) - max(bbox[0], h[0])
    best = max(range(len(header_boxes)), key=lambda i: overlap(header_boxes[i]))
    if overlap(header_boxes[best]) > 0:
        return best
    cx = (bbox[0] + bbox[2]) / 2
    return min(range(len(header_boxes)), key=lambda i: abs(cx - (header_boxes[i][0] + header_boxes[i][2]) / 2))


def _geometry_candidates(page: int, lines: list[Line]) -> list[Candidate]:
    out = []
    header_boxes: list[tuple[Any, ...]] | None = None
    cols: tuple[int, int | None, int | None] | None = None
    for row in _rows_from_geometry(lines):
        if len(row) < 2:
            continue
        hc = _header_columns([ln.text for ln in row])
        if hc:
            header_boxes, cols = [ln.bbox for ln in row], hc
            continue
        if header_boxes and cols is not None:  # set together from the header row
            by_col: dict[int, list[Line]] = {}
            for ln in row:
                by_col.setdefault(_column_of(ln.bbox, header_boxes), []).append(ln)
            cells = [(" ".join(l.text for l in by_col.get(i, [])), _union([l.bbox for l in by_col[i]]) if by_col.get(i) else None,
                      by_col[i][0] if by_col.get(i) else None) for i in range(len(header_boxes))]
            cand = _row_candidate(page, cells, cols[1], cols[2])
        else:
            cand = _row_candidate(page, [(ln.text, ln.bbox, ln) for ln in row], None)
        if cand:
            out.append(cand)
    return out


def _line_in(bbox: Any, lines: list[Line]) -> Line | None:
    if not bbox:
        return None
    for ln in lines:
        cx, cy = (ln.bbox[0] + ln.bbox[2]) / 2, (ln.bbox[1] + ln.bbox[3]) / 2
        if bbox[0] - 1 <= cx <= bbox[2] + 1 and bbox[1] - 1 <= cy <= bbox[3] + 1:
            return ln
    return None


def _pdf_tables(pdf: str | Path | bytes, doc: ParsedDocument) -> dict[int, tuple[list[Candidate], list[tuple[Any, ...]]]]:
    """pymupdf find_tables(): {page: (candidates, table bboxes)}. Empty when the PDF cannot be read."""
    import pymupdf as fitz
    try:
        fdoc = fitz.open(stream=pdf, filetype="pdf") if isinstance(pdf, (bytes, bytearray)) else fitz.open(str(pdf))
    except (RuntimeError, ValueError, OSError):
        return {}
    clean = {p.number: [ln for ln in p.lines if not ln.suspicious] for p in doc.pages}
    out: dict[int, tuple[list[Candidate], list[tuple[Any, ...]]]] = {}
    with fdoc:
        for pno, page in enumerate(fdoc.pages(), start=1):
            try:
                tables = page.find_tables().tables
            except (RuntimeError, ValueError, AttributeError):
                continue
            cands, boxes = [], []
            for t in tables:
                boxes.append(tuple(t.bbox))
                rows = t.extract()
                start, offered, unit_col = 0, None, None
                for h_idx in range(min(HEADER_SEARCH_ROWS, len(rows))):     # a title row may sit above the header
                    if hc := _header_columns([c or "" for c in rows[h_idx]]):
                        start, offered, unit_col = h_idx + 1, hc[1], hc[2]
                        break
                    if sum(1 for c in rows[h_idx] if (c or "").strip()) > 1:   # a data row: no header in this table
                        break
                for r_idx in range(start, len(rows)):
                    texts = rows[r_idx]
                    boxes_r = t.rows[r_idx].cells if r_idx < len(t.rows) else [None] * len(texts)
                    cells = [((txt or "").replace("\n", " "), bb, _line_in(bb, clean.get(pno, []))) for txt, bb in zip(texts, boxes_r, strict=False)]
                    cand = _row_candidate(pno, cells, offered, unit_col)
                    if cand:
                        cands.append(cand)
            if tables:
                out[pno] = (cands, boxes)
    return out


def _inside(ln: Line, boxes: list[tuple[Any, ...]]) -> bool:
    cx, cy = (ln.bbox[0] + ln.bbox[2]) / 2, (ln.bbox[1] + ln.bbox[3]) / 2
    return any(b[0] - 1 <= cx <= b[2] + 1 and b[1] - 1 <= cy <= b[3] + 1 for b in boxes)


def table_candidates(doc: ParsedDocument, pdf: str | Path | bytes | None = None) -> list[Candidate]:
    found = _pdf_tables(pdf, doc) if pdf is not None else {}
    out: list[Candidate] = []
    for p in doc.pages:
        lines = [ln for ln in p.lines if not ln.suspicious]
        cands, boxes = found.get(p.number, ([], []))
        out += cands
        out += _geometry_candidates(p.number, [ln for ln in lines if not _inside(ln, boxes)])
    return out


def candidates(doc: ParsedDocument, pdf: str | Path | bytes | None = None) -> list[Candidate]:
    """Single-line label/value pairs first (one line is the tightest quote), then table rows."""
    return line_candidates(doc) + table_candidates(doc, pdf)


# ---------------------------------------------------------------- matching
def _extra_words(label: str, param_aliases: tuple[str, ...], spec_label: str = "") -> int:
    """Words of `label` beyond the best dictionary alias, filler and numbers. Words the spec clause's own label
    also uses are not extra: the spec asked for exactly that ("Efficiency in double-conversion mode")."""
    key = label_key(label).split()
    spec_words = set(label_key(spec_label).split())
    best = max((a.split() for a in param_aliases if all(w in key for w in a.split())), key=len, default=[])
    return len([w for w in key if w not in best and w not in spec_words and w not in _FILLER and not re.fullmatch(r"\d+", w)])


def _mostly_non_latin(segment: str) -> bool:
    """Indic scripts write vowel signs as combining marks, so marks count as letters of that script."""
    letters = [ch for ch in segment if ch.isalpha() or unicodedata.category(ch).startswith("M")]
    return sum(not ch.isascii() for ch in letters) > len(letters) / 2


def matching_label(label: str) -> str:
    """A bilingual label ('<Tamil / Hindi text> / Rated power (ONAN)') is matched on its Latin-script part;
    a segment written mostly in another script is a translation of the other, not extra words."""
    text = (label or "").replace("\xa0", " ")
    parts = [p for p in re.split(r"\s+/\s+", text) if p.strip()]
    kept = [p for p in parts if not _mostly_non_latin(p)]
    return " / ".join(kept) if kept and len(kept) < len(parts) else text


def substituted_words(spec_label: str, sub_label: str, equivalent: tuple[str, ...] = ()) -> tuple[list[str], list[str]] | None:
    """(spec-only words, datasheet-only words) when each label has words the other lacks: one condition was
    swapped for another (ONAN -> ONAF, winding -> top-oil, full load -> 50% load), so the number may describe a
    different quantity. Filler words and the parameter's dictionary-equivalent qualifiers (peak = dynamic for the
    peak withstand current) do not count; a label that only adds or only drops words is not a swap."""
    ignore = _FILLER | {w for q in equivalent for w in q.split()}
    a = set(label_key(spec_label).split()) - ignore
    b = set(label_key(sub_label).split()) - ignore
    return (sorted(a - b), sorted(b - a)) if a - b and b - a else None


def core_words(label: str) -> frozenset[str]:
    """What a label measures once qualifiers (rated, peak, short time ...), filler, numbers and units are removed:
    'Peak withstand current' and 'Rated short-time withstand current (3 s)' both measure a 'current'."""
    drop = _FILLER | {w for q in qualifier_words() for w in q.split()}
    return frozenset(w for w in label_key(label).split()
                     if w not in drop and not re.search(r"\d", w) and not re.fullmatch(UNITS, w, re.I))


def _has_number(value: str) -> bool:
    return bool(re.search(r"\d", value or ""))


@dataclass
class _MatchCtx:
    """What the clause asks for, resolved once per `match` call."""
    parameter: str
    aliases: list[str]
    spec_unit: str | None
    numeric: bool
    spec_param: Any
    keys: list[str]
    spec_core: frozenset[str]


@dataclass
class _MatchState:
    """Fallback candidates collected while scanning; used only if no direct hit is found."""
    fuzzy: tuple[Candidate, float] | None = None
    fuzzy_note: str = ""
    qual: tuple[Candidate, str] | None = None
    no_number: Match | None = None      # a numeric clause's label found, but no number beside it ("TBA", a split row)
    sibling: tuple[Candidate, str] | None = None   # same quantity, other qualifiers (peak vs short-time withstand)


def _note_sibling(c: Candidate, label: str, cp: Any, unit: str | None, ctx: _MatchCtx, st: _MatchState) -> None:
    """A different known parameter that measures the same quantity with a swapped qualifier: tell an engineer."""
    if not (ctx.numeric and st.sibling is None and unit and ctx.spec_core and core_words(label) == ctx.spec_core):
        return
    spec_q, sub_q = label_qualifiers(ctx.parameter), label_qualifiers(label)
    swapped = (spec_q - sub_q - {_ALWAYS_EQUIVALENT}, sub_q - spec_q - {_ALWAYS_EQUIVALENT})
    if all(swapped):                       # one qualifier swapped for another, not merely dropped
        st.sibling = (c, f"label differs by qualifier: {', '.join(sorted(swapped[0] | swapped[1]))} "
                         f"('{label}' is {cp.name}, not {ctx.spec_param.name})")   # an engineer is told it is there


def _known_param_hit(c: Candidate, label: str, cp: Any, unit: str | None, ctx: _MatchCtx, st: _MatchState) -> Match | None:
    """The candidate's label and the spec's are both known dictionary parameters. A Match, or None to skip it."""
    if cp.id != ctx.spec_param.id:                             # a different, known parameter: never a match ...
        _note_sibling(c, label, cp, unit, ctx, st)
        return None
    if ctx.numeric and not ctx.spec_unit and unit and unit_fits(cp, unit) is False:
        return None
    if _extra_words(label, cp.aliases, ctx.parameter) >= 2:  # e.g. "Rated voltage of auxiliary circuits"
        if st.fuzzy is None or st.fuzzy[1] < 100:
            st.fuzzy, st.fuzzy_note = (c, 100.0), f"label '{label}' says more than '{cp.name}'"
        return None
    other = also_named(label, cp) if ctx.numeric else None
    if other is not None:                               # e.g. IEC 60947 Uimp vs IEC 62271 lightning impulse
        if st.qual is None:
            words = sorted(label_qualifiers(ctx.parameter) ^ label_qualifiers(label))
            st.qual = (c, f"label differs by qualifier: {', '.join(words) or 'wording'} ('{label}' may also mean "
                          f"{other.name})")
        return None
    diff = min((qualifier_difference(k, label, cp) for k in [ctx.parameter, *ctx.aliases]), key=len)
    swap = substituted_words(ctx.parameter, label, cp.qualifier_equivalent) if ctx.numeric else None
    if ctx.numeric and (diff or swap):                  # A4-03: rated vs test, ONAN vs ONAF ... never a silent pass
        if st.qual is None:
            what = ", ".join(diff) if diff or swap is None else f"'{' '.join(swap[0])}' vs '{' '.join(swap[1])}'"
            st.qual = (c, f"label differs by qualifier: {what}")
        return None
    return Match(c, "dictionary")


def _same_label(a: str, b: str) -> bool:
    """Word for word, ignoring a space or hyphen the printer or scanner dropped ('cross-section' = 'crosssection')."""
    return a == b or a.replace(" ", "") == b.replace(" ", "")


def _label_hit(c: Candidate, label: str, ck: str, unit: str | None, ctx: _MatchCtx,
               st: _MatchState) -> tuple[Match | None, bool]:
    """(direct hit, skip). `skip` means the candidate is settled and gets no fuzzy scoring."""
    cp = resolve(label)
    if ck and _same_label(ck, label_key(ctx.parameter)):        # the spec's own label, word for word
        return Match(c, "dictionary" if cp else "exact"), False
    if ctx.spec_param and cp:
        hit = _known_param_hit(c, label, cp, unit, ctx, st)
        return hit, hit is None
    if ck and ck in ctx.keys:
        return Match(c, "exact"), False
    return None, False


_HEAD_UNITS = {"m", "bar", "kpa", "mpa", "psi"}


def _head_as_pressure(ctx: _MatchCtx, label: str, unit: str) -> bool:
    """A pump head asked in metres may be offered in bar (or the reverse): the label must say 'head' on both sides."""
    return ((ctx.spec_unit or "").lower() in _HEAD_UNITS and unit.lower() in _HEAD_UNITS and "head" in label_key(label).split()
            and "head" in label_key(ctx.parameter).split())


def _consider(c: Candidate, ctx: _MatchCtx, st: _MatchState) -> Match | None:
    """One candidate: a Match to return at once, or None after recording any fallback in `st`."""
    unit = value_unit(c.value) if ctx.numeric else None
    unit_clash = bool(ctx.numeric and ctx.spec_unit and unit and dimension_agrees(ctx.spec_unit, unit) is False)
    if unit_clash and not (unit and _head_as_pressure(ctx, c.label, unit)):
        return None
    label = matching_label(c.label)
    ck = label_key(label)
    hit, skip = _label_hit(c, label, ck, unit, ctx, st)
    if skip:
        return None
    if hit is not None:
        if ctx.numeric and not _has_number(c.value):
            nn = st.no_number
            if nn is None or (is_not_provided(c.value) and not is_not_provided(nn.candidate.value)):
                st.no_number = hit                             # an explicit "TBD" beats a label split from its value
            return None
        return hit
    score = max((fuzz.token_set_ratio(ck, k) for k in ctx.keys), default=0.0)
    if score >= FUZZY_MIN and (st.fuzzy is None or score > st.fuzzy[1]):
        st.fuzzy, st.fuzzy_note = (c, score), f"label '{label}' only resembles '{ctx.parameter}' (score {score:.0f})"
    return None


_GENERIC_QUALIFIERS = frozenset({
    "rated", "nominal", "maximum", "max", "minimum", "min", "peak", "typical", "typ", "average", "continuous", "guaranteed", "total",
    "sensible", "net", "gross", "european", "eco", "shut-off", "shutoff", "no-load", "full-load", "part-load", "duty", "standby"})
_CONDITION_TAIL = re.compile(r"(?:\b(?:at|in|during|under|with|for|when)\b|@).*$|\(.*?\)|,.*$")


def _head_words(label: str) -> frozenset[str]:
    """The quantity a label names with its operating condition ('at 50% load', '(0.5 s)', ', in air') and generic
    qualifier adjectives (rated, peak, typical ...) taken off."""
    text = _CONDITION_TAIL.sub(" ", matching_label(label).lower())
    drop = _FILLER | _GENERIC_QUALIFIERS
    return frozenset(w for w in label_key(text).split() if w not in drop and not re.search(r"\d", w))


def _generic_qualifier_hit(parameter: str, numeric: bool, cands: list[Candidate]) -> Match | None:
    """A datasheet label that names the same quantity as the clause but under another qualifier or condition (rated vs
    maximum, 1 s vs 0.5 s, in air vs buried). Never a pass: the match kind 'qualifier' goes to an engineer."""
    want = _head_words(parameter)
    if not want:
        return None
    for c in cands:
        if label_key(c.label) == label_key(parameter) or _head_words(c.label) != want:
            continue
        if numeric and not _has_number(c.value):
            continue
        return Match(c, "qualifier", f"label differs by qualifier or condition: '{c.label}' vs '{parameter}'")
    return None


def _with_label_halves(cands: list[Candidate]) -> list[Candidate]:
    """'Wirkungsgrad / Efficiency' (two Latin-script languages, one label): each half is also tried on its own."""
    out: list[Candidate] = []
    for c in cands:
        out.append(c)
        parts = [x.strip() for x in re.split(r"\s+/\s+", c.label) if x.strip()]
        if len(parts) == 2 and all(re.search(r"[A-Za-z]", x) for x in parts):
            out += [replace(c, label=x) for x in parts]
    return out


def match(parameter: str, aliases: list[str], spec_unit: str | None, numeric: bool, cands: list[Candidate]) -> Match | None:
    """Dictionary first, then an exact label, then fuzzy (which an engineer must confirm).
    A line whose label names a *different* dictionary parameter is never matched, and a value whose
    unit dimension disagrees with the spec's (kV vs kA) is never matched."""
    cands = _with_label_halves(cands)
    spec_param = resolve(parameter) or next((p for p in map(resolve, aliases) if p), None)
    keys = [label_key(k) for k in [parameter, *aliases] if label_key(k)]
    ctx = _MatchCtx(parameter, aliases, spec_unit, numeric, spec_param, keys, core_words(parameter))
    st = _MatchState()
    for c in cands:
        hit = _consider(c, ctx, st)
        if hit is not None:
            return hit
    if st.no_number:
        return st.no_number
    if st.qual:
        return Match(st.qual[0], "qualifier", st.qual[1])
    if st.sibling:
        return Match(st.sibling[0], "qualifier", st.sibling[1])
    if (generic := _generic_qualifier_hit(parameter, numeric, cands)) is not None:
        return generic
    if st.fuzzy:
        return Match(st.fuzzy[0], "fuzzy", st.fuzzy_note)
    return None
