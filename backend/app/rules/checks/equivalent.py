"""'Or equivalent' in the offered value is a claim, not a match (A4-06): EQUIVALENT_CLAIMED -> NEEDS_REVIEW."""
from __future__ import annotations

import re

from app.rules.checks import CheckInput, register
from app.rules.verdict import NEEDS_REVIEW, Verdict

EQUIVALENT = re.compile(r"\b(or (approved )?equal|equivalent|in lieu|alternative)\b", re.I)


@register("equivalent")
def equivalent(inp: CheckInput) -> Verdict | None:
    if EQUIVALENT.search(inp.sub_text or ""):
        return Verdict(NEEDS_REVIEW, "EQUIVALENT_CLAIMED: submittal says 'or equivalent'; engineer must confirm")
    return None
