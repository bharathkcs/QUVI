"""Range clauses such as "11-33 kV" or "-5 to 50 C". A single offered value must lie inside the range; an
offered range must cover the whole spec range. Anything else needs an engineer."""
from __future__ import annotations

import re

from app.rules.checks import CheckInput, register
from app.rules.units import IncompatibleUnits, fmt, to_base
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW, Verdict

_RANGE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:-|–|to|\.\.)\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_range(text: str) -> tuple[float, float] | None:
    m = _RANGE.match(str(text or ""))
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if lo <= hi else (hi, lo)


def _base(v: float, unit: str | None) -> float:
    return to_base(v, unit)[0] if unit else v


@register("range")
def range_check(inp: CheckInput) -> Verdict:
    spec = parse_range(inp.spec_value)
    if spec is None:
        return Verdict(NEEDS_REVIEW, f"spec range not readable: {inp.spec_value}")
    try:
        if to_base(1, inp.spec_unit)[1] != to_base(1, inp.sub_unit or inp.spec_unit)[1]:
            return Verdict(NEEDS_REVIEW, f"incompatible units: '{inp.spec_unit}' vs '{inp.sub_unit}'")
        lo, hi = _base(spec[0], inp.spec_unit), _base(spec[1], inp.spec_unit)
        sub_unit = inp.sub_unit or inp.spec_unit
        offered = parse_range(inp.sub_value)
        if offered is not None:
            olo, ohi = _base(offered[0], sub_unit), _base(offered[1], sub_unit)
            if olo <= lo and ohi >= hi:
                return Verdict(COMPLIES, f"offered range {inp.sub_value} covers {inp.spec_value} {inp.spec_unit or ''}".strip())
            return Verdict(NEEDS_REVIEW, f"offered range {inp.sub_value} does not cover {inp.spec_value}; engineer to confirm")
        v = _base(float(inp.sub_value), sub_unit)
    except IncompatibleUnits as e:
        return Verdict(NEEDS_REVIEW, f"incompatible units: {e}")
    except (TypeError, ValueError):
        return Verdict(NEEDS_REVIEW, f"non-numeric value '{inp.sub_value}'")
    ok = lo <= v <= hi
    return Verdict(COMPLIES if ok else DEVIATES,
                   f"{fmt(float(inp.sub_value))} {'inside' if ok else 'outside'} {fmt(spec[0])}-{fmt(spec[1])} {inp.spec_unit or ''}".strip())
