"""A4-10 check: IP code digit by digit (IEC 60529, A4-05)."""
import pytest

from app.rules.checks import CheckInput, run_check
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW


@pytest.mark.parametrize("spec,sub,want", [
    ("IP54", "IP4X", DEVIATES), ("IP4X", "IP42", COMPLIES), ("IP42", "IP4X", NEEDS_REVIEW), ("IP66", "IP67", NEEDS_REVIEW),
    ("IP65", "IP66", COMPLIES), ("IP54", "IP 55", COMPLIES), ("IP54", "rated", NEEDS_REVIEW),
])
def test_ip_rating(spec, sub, want):
    assert run_check("ip_rating", CheckInput(spec, None, sub, None)).verdict == want
