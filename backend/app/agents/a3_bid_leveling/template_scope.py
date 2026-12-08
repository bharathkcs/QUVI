"""Scope lines from the category template, read by rules (no AI needed).

The rules extractor (`extract.py`) knows a few fixed scope cues (freight, commissioning, FAT, spares). Every other line
of a category's scope template (generator: transfer switch, enclosure, fuel tank, installation; transformer: oil fill,
routine tests ...) used to be "not mentioned" unless the AI read the bid. This pass reads those lines with the
template's own keywords and the same inclusion / exclusion rules, so the comparison also works when the AI is off or
out of credit:
- a line naming the item and saying included / inclusive / in our scope -> included;
- a line naming it with "not included / not in our scope / extra / charged separately / can be offered" -> excluded,
  with the price on that line when one is printed;
- the item named on the bid's own total-price line -> included in that price;
- a sentence wrapped over several lines ("inclusive of freight, enclosure," / "fuel tank, ATS:" / "INR 47,90,000") is
  read as one: the lines before the hit are joined while they end mid-sentence (comma, colon, "of", "and", "with").
It only fills scope lines that have no evidence yet; anything the fixed cues or the AI found is left as it was.
"""
from __future__ import annotations

import re
from typing import Any

from app.agents.a3_bid_leveling.extract import _TERMS_ONLY, Evidence, VendorBid, bid_lines
from app.rules.leveling_rules import EXCLUSION, INCLUSION, classify_clause, money_amounts

_SUFFIX = r"(?:s|es|ed|ing|ation|ations)?"
_EXCL = re.compile(r"\bnot (?:been )?included\b|\bnot in (?:our|vendor'?s?) scope\b|charged separately|can be offered|"
                   r"\bextra\b|\bexcluded\b", re.I)
_INCL = re.compile(r"\bincluded\b|\binclusive\b|\bincludes?\b|\bin our scope\b", re.I)
_OPEN_END = re.compile(r"(?:,|:|\bof|\band|\bwith|\bincluding)\s*$", re.I)
MAX_WRAP = 3


def keyword_pattern(keywords: list[str]) -> re.Pattern[str] | None:
    words = [re.escape(k.strip()) for k in keywords if k and k.strip()]
    return re.compile(r"\b(?:" + "|".join(words) + r")" + _SUFFIX + r"\b", re.I) if words else None


def _sentence(lines: list[Any], i: int) -> str:
    """The hit line plus the earlier lines of the same wrapped sentence."""
    start = i
    while start > 0 and i - start < MAX_WRAP and _OPEN_END.search(lines[start - 1].text):
        start -= 1
    return " ".join(ln.text for ln in lines[start:i + 1])


def _evidence(vb: VendorBid, ln: Any, text: str, spec_warranty_months: float | None) -> Evidence | None:
    cl = classify_clause(text, spec_warranty_months)
    if cl.category in _TERMS_ONLY:
        return None
    if cl.clause_type == EXCLUSION or _EXCL.search(text):
        amts = money_amounts(ln.text)
        return Evidence("excl", amts[0] if amts else None, ln)
    if cl.clause_type == INCLUSION or _INCL.search(text) or ln is vb.total_line:
        return Evidence("incl", None, ln)
    return None


def add_template_scope(vb: VendorBid, tpl: list[dict[str, Any]], spec_warranty_months: float | None) -> None:
    """Fill the template's scope lines that have no evidence yet from the bid's own words (in place)."""
    lines = bid_lines(vb.doc)
    for item in tpl:
        code = item.get("code")
        if not code or code == "main_equipment" or vb.scope.get(code):
            continue
        rx = keyword_pattern(list(item.get("keywords") or []))
        if rx is None:
            continue
        found = [ev for i, ln in enumerate(lines)
                 if rx.search(ln.text) and (ev := _evidence(vb, ln, _sentence(lines, i), spec_warranty_months))]
        if found:
            vb.scope[code] = found
