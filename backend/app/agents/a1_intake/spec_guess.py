"""A package proposal from a real-world spec that has no "Section 26 13 00 - ..." heading.

City bid packets and utility RFPs start with a letterhead and the solicitation number; the equipment is named a few lines
down ("GENERATOR FOR BUILDING 201", "15KV PADMOUNT SWITCHGEAR", "15 kV, 600 Amp, ... Padmount Switch"). The first line
near the top that names known equipment gives the package: a code prefix, a scope-template category, a short title with
the rating when one is stated nearby, and the index of the line (the proposal's source). Rules only; nothing is guessed
from boilerplate further down the document.
"""
from __future__ import annotations

import re
from typing import Any

SCAN_LINES = 40           # only the top of the document: the equipment is named there, terms and conditions come later
RATING_LOOKAHEAD = 12     # lines after the equipment line searched for its rating

# (prefix, category, name, pattern, rating units): most specific first, so "transfer switch" is not read as "switch"
_EQUIPMENT: list[tuple[str, str, str, re.Pattern[str], str]] = [
    ("ATS", "transfer_switch", "Transfer switch", re.compile(r"\btransfer\s+switch(?:es)?\b", re.I), r"A|amps?"),
    ("SWG", "switchgear", "Switchgear", re.compile(r"\bswitch\s*gears?\b", re.I), r"kV"),
    ("SWG", "switchgear", "Padmount switch", re.compile(r"\bpad[\s-]?mount(?:ed)?\s+switch(?:es)?\b", re.I), r"kV"),
    ("TRF", "transformer", "Transformer", re.compile(r"\btransformers?\b", re.I), r"kVA|MVA"),
    ("GEN", "generator", "Generator", re.compile(r"\b(?:generators?|gen[\s-]?sets?)\b", re.I), r"kW|kVA"),
    ("UPS", "ups", "UPS", re.compile(r"\bUPS\b|\buninterruptible power suppl(?:y|ies)\b", re.I), r"kVA|kW"),
    ("CH", "chiller", "Chiller", re.compile(r"\bchillers?\b", re.I), r"TR|tons?|kW"),
]


def _rating(lines: list[str], start: int, units: str) -> str | None:
    pat = re.compile(rf"(?<![\w.])(\d{{1,5}}(?:\.\d+)?)\s*({units})\b", re.I)
    for text in lines[start:start + RATING_LOOKAHEAD]:
        m = pat.search(text)
        if m:
            unit = next((u for u in units.split("|") if u.lower() == m.group(2).lower()), m.group(2))
            return f"{m.group(1)} {unit.rstrip('s?')}"
    return None


def guess_package(lines: list[str]) -> dict[str, Any] | None:
    """{prefix, category, title, line_index} from the first equipment line in the top SCAN_LINES lines, else None."""
    top = lines[:SCAN_LINES]
    for i, text in enumerate(top):
        for prefix, category, name, pattern, units in _EQUIPMENT:
            if pattern.search(text):
                rating = _rating(top, i, units)
                title = f"{rating} {name.lower()}" if rating else name
                return {"prefix": prefix, "category": category, "title": title, "line_index": i}
    return None


def next_code(prefix: str, taken: set[str]) -> str:
    """PREFIX-01, PREFIX-02, ... the first one not already used in the project or in this upload."""
    n = 1
    while f"{prefix}-{n:02d}" in taken:
        n += 1
    return f"{prefix}-{n:02d}"
