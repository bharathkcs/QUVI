"""A4-10 check: 'or equivalent' claim (A4-06)."""
import pytest

from app.rules.checks import CheckInput, run_check
from app.rules.verdict import NEEDS_REVIEW


@pytest.mark.parametrize("text", ["17.5 kV or equivalent", "IEC 62271-200 or approved equal", "in lieu of IP54",
                                  "alternative design"])
def test_claim_needs_review(text):
    v = run_check("equivalent", CheckInput(sub_text=text))
    assert v.verdict == NEEDS_REVIEW and "EQUIVALENT_CLAIMED" in v.rule


def test_plain_value_says_nothing():
    assert run_check("equivalent", CheckInput(sub_text="17.5 kV")) is None
