"""Specs written as a numbered fill-in form (TRACK03 follow-up): bid packets that list requirements as "1. Kohler
300REOZJ, 300kW, 277/480 Volt ...", with an answer blank ("_1________") after each item, sub-items "a. ...", and section
headings in capitals (ENGINE, CONTROL PANEL, FUEL TANK). Used only when a spec has no "x.y" clauses, and only on pages
that carry answer blanks, so the bidding instructions and contract forms of the same packet are not read as requirements.

`form_items(spec)` returns (code, text, first line) per item; the Submittal check turns each into a requirement with its
usual rules (minimum / maximum / range / standard / unassessed). Each item keeps the line it starts on as its source.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

from app.parsing.pdf import Line, ParsedDocument

if TYPE_CHECKING:
    from app.agents.a4_submittal.agent import Requirement

_BLANK = re.compile(r"^[_\s]*\d{0,2}[a-z]?[_\s]*_{4,}[_\s]*$")
_DESCRIBE = re.compile(r"^describe\s*:", re.I)
_ITEM = re.compile(r"^(\d{1,2})\.\s+(.+)$")
_SUB = re.compile(r"^([a-z])\.\s*(.*)$")
_HEADING = re.compile(r"^[A-Z][A-Z&/ ,\-]{2,40}$")
FORM_PAGE_MIN_BLANKS = 3          # a page with at least this many answer blanks is part of the form
MAX_CONTINUATION = 4              # wrapped lines joined to one item
_FORM_RATING = re.compile(r"(?<![\d.])(\d{1,5}(?:\.\d+)?)\s*(kW|kVA)\b", re.I)


def _form_pages(spec: ParsedDocument) -> list[list[Line]]:
    pages = []
    for p in spec.pages:
        lines = [ln for ln in p.lines if not ln.suspicious]
        if sum(bool(_BLANK.match(ln.text.strip())) for ln in lines) >= FORM_PAGE_MIN_BLANKS:
            pages.append(lines)
    return pages


def _noise(pages: list[list[Line]]) -> set[str]:
    """Running headers / footers: text that repeats on two or more form pages."""
    seen = Counter(t for lines in pages for t in {ln.text.strip() for ln in lines})
    return {t for t, n in seen.items() if n >= 2 and len(pages) >= 2}


def _skip(t: str, noise: set[str]) -> bool:
    return not t or t in noise or t.isdigit() or bool(_BLANK.match(t)) or bool(_DESCRIBE.match(t))


def form_items(spec: ParsedDocument) -> list[tuple[str, str, Line]]:
    pages = _form_pages(spec)
    noise = _noise(pages)
    section, parent = "General", ""
    items: list[list[object]] = []          # [code, text, line, continuation count]
    for lines in pages:
        for ln in lines:
            t = ln.text.strip()
            if _skip(t, noise):
                continue
            if _HEADING.match(t) and len(t.split()) <= 5:
                section = t.title()
                items.append(["", "", ln, MAX_CONTINUATION])         # closes the previous item
                continue
            if (m := _ITEM.match(t)):
                parent = m.group(1)
                items.append([f"{section} {parent}", m.group(2), ln, 0])
            elif (s := _SUB.match(t)) and parent:
                items.append([f"{section} {parent}{s.group(1)}", s.group(2), ln, 0])
            elif items and int(str(items[-1][3])) < MAX_CONTINUATION and items[-1][0]:
                items[-1][1] = f"{items[-1][1]} {t}".strip()
                items[-1][3] = int(str(items[-1][3])) + 1
    return [(str(c), re.sub(r"\s+", " ", str(b)).strip(), ln) for c, b, ln, _ in items if c and str(b).strip()
            and isinstance(ln, Line)]


def form_requirement(code: str, body: str, ln: Line) -> Requirement | None:
    """A fill-in form item: a stated kW / kVA size is the minimum rated output; anything else as a clause."""
    from app.agents.a4_submittal.agent import Requirement, _clause_requirement   # agent imports this module lazily
    m = _FORM_RATING.search(body)
    if m:
        return Requirement(code, "Rated output", "min", m.group(1), m.group(2), True, ln, {"raw": body})
    return _clause_requirement(code, body, ln)
