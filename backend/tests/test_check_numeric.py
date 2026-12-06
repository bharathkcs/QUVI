"""A4-10 check: numeric_min / numeric_max / numeric_equals (unit-aware)."""
import pytest

from app.rules.checks import CheckInput, run_check
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW


@pytest.mark.parametrize("name,spec,su,sub,uu,want", [
    ("numeric_min", "15", "kV", "17.5", "kV", COMPLIES), ("numeric_min", "15", "kV", "12", "kV", DEVIATES),
    ("numeric_min", "15", "kV", "15000", "V", COMPLIES), ("numeric_min", "5", "years", "60", "months", COMPLIES),
    ("numeric_max", "1800", "kg", "1584", "kg", COMPLIES), ("numeric_max", "1800", "kg", "2", "t", DEVIATES),
    ("numeric_equals", "50", "Hz", "50", "Hz", COMPLIES), ("numeric_equals", "50", "Hz", "60", "Hz", DEVIATES),
    ("numeric_min", "15", "kV", "15", "kA", NEEDS_REVIEW), ("numeric_min", "15", "kV", "abc", "kV", NEEDS_REVIEW),
])
def test_numeric(name, spec, su, sub, uu, want):
    assert run_check(name, CheckInput(spec, su, sub, uu)).verdict == want


def test_rule_text_is_in_the_spec_unit():
    v = run_check("numeric_min", CheckInput("15", "kV", "12000", "V"))
    assert v.verdict == DEVIATES and v.rule == "12 < 15 kV"
