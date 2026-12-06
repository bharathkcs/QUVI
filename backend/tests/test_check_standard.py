"""A4-10 check: named standard, 'or approved equal'."""
from app.rules.checks import CheckInput, run_check
from app.rules.verdict import COMPLIES, NEEDS_REVIEW


def test_same_standard_complies_whatever_the_spacing():
    assert run_check("standard", CheckInput("IEC 62271-200", None, "iec  62271-200", None)).verdict == COMPLIES


def test_other_standard_needs_an_engineer():
    assert run_check("standard", CheckInput("IEC 62271-200", None, "IEEE C37.20.2", None)).verdict == NEEDS_REVIEW
