"""Numeric min / max / equals with unit conversion (BR-32). Decides in base units, explains in the spec's unit."""
from __future__ import annotations

from app.rules.checks import CheckInput, register
from app.rules.units import Comparison, IncompatibleUnits, compare, fmt, isclose
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW, Verdict


def _compare(inp: CheckInput) -> Comparison | Verdict:
    """The comparison in base units, or the NEEDS_REVIEW verdict when the values cannot be compared."""
    try:
        return compare(float(inp.spec_value), inp.spec_unit, float(inp.sub_value), inp.sub_unit)
    except IncompatibleUnits as e:
        return Verdict(NEEDS_REVIEW, f"incompatible units: {e}")
    except (TypeError, ValueError):
        return Verdict(NEEDS_REVIEW, f"non-numeric value '{inp.sub_value}'")


@register("numeric_min")
def numeric_min(inp: CheckInput) -> Verdict:
    c = _compare(inp)
    if isinstance(c, Verdict):
        return c
    ok = c.sub_base >= c.spec_base or isclose(c.sub_base, c.spec_base)
    return Verdict(COMPLIES if ok else DEVIATES, f"{fmt(c.sub_disp)} {'>=' if ok else '<'} {fmt(c.spec_disp)} {c.disp_unit}")


@register("numeric_max")
def numeric_max(inp: CheckInput) -> Verdict:
    c = _compare(inp)
    if isinstance(c, Verdict):
        return c
    ok = c.sub_base <= c.spec_base or isclose(c.sub_base, c.spec_base)
    return Verdict(COMPLIES if ok else DEVIATES, f"{fmt(c.sub_disp)} {'<=' if ok else '>'} {fmt(c.spec_disp)} {c.disp_unit}")


@register("numeric_equals")
def numeric_equals(inp: CheckInput) -> Verdict:
    c = _compare(inp)
    if isinstance(c, Verdict):
        return c
    ok = isclose(c.sub_base, c.spec_base)
    return Verdict(COMPLIES if ok else DEVIATES, f"{fmt(c.sub_disp)} {'==' if ok else '!='} {fmt(c.spec_disp)} {c.disp_unit}")
