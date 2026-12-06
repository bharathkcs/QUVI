"""A4-10 check: range clauses ("11-33 kV", "-5 to 50 C")."""
import pytest

from app.rules.checks import CheckInput, run_check
from app.rules.checks.range import parse_range
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW


@pytest.mark.parametrize("spec,su,sub,uu,want", [
    ("11 to 33", "kV", "22", "kV", COMPLIES), ("11 to 33", "kV", "36", "kV", DEVIATES),
    ("11 to 33", "kV", "22000", "V", COMPLIES), ("-5 to 50", "C", "-10", "C", DEVIATES),
    ("-5 to 50", "C", "-10 to 55", "C", COMPLIES), ("-5 to 50", "C", "0 to 40", "C", NEEDS_REVIEW),
    ("11 to 33", "kV", "22", "kA", NEEDS_REVIEW), ("bad", "kV", "22", "kV", NEEDS_REVIEW),
    ("11 to 33", "kV", "n/a", "kV", NEEDS_REVIEW),
])
def test_range(spec, su, sub, uu, want):
    assert run_check("range", CheckInput(spec, su, sub, uu)).verdict == want


def test_parse_range_orders_bounds():
    assert parse_range("50 to -5") == (-5.0, 50.0)
    assert parse_range("11-33") == (11.0, 33.0)
    assert parse_range("IEC 62271") is None


def test_range_clause_end_to_end(tmp_path):
    from tests.test_a4_step3 import check, run
    env = run(tmp_path, ["1.8 Ambient temperature: -5 to 50 C"], ["Ambient temperature: -10 to 55 C"])
    c = check(env, "1.8")
    assert c["operator"] == "range" and c["verdict"] == COMPLIES
