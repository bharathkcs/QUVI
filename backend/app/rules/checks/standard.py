"""Named standard, "or approved equal" (BR-33): the exact standard complies; any other standard needs an engineer.
A withdrawn (superseded) standard is also NEEDS_REVIEW, with the note "withdrawn, replaced by X" so the engineer
sees why; the list lives in config/standards_withdrawn.yaml."""
from __future__ import annotations
from typing import Any

import re

from app.config import load_yaml
from app.rules.checks import CheckInput, register
from app.rules.verdict import COMPLIES, NEEDS_REVIEW, Verdict

_DASHES = re.compile(r"[‐-―−]")     # Unicode hyphens / dashes / minus written for '-'


def norm_dashes(text: str) -> str:
    return _DASHES.sub("-", text)


def norm_standard(s: Any) -> str:
    """'IEC 62040-3.' (a sentence full stop), 'IEC 62040-3' typed with a Unicode hyphen or a no-break space, and
    'IEC 62040-3' name the same standard."""
    t = norm_dashes(str(s))
    return re.sub(r"[\s_]+", " ", t).strip().rstrip(".,;:-").strip().upper()


def withdrawn_standards() -> dict[str, str]:
    """Withdrawn standard -> replacement, keys normalised like offered values (config/standards_withdrawn.yaml)."""
    table = load_yaml("standards_withdrawn.yaml").get("withdrawn") or {}
    return {norm_standard(k): str(v) for k, v in table.items()}


@register("standard")
def standard(inp: CheckInput) -> Verdict:
    if norm_standard(inp.sub_value) == norm_standard(inp.spec_value):
        return Verdict(COMPLIES, "exact standard")
    offered = norm_standard(inp.sub_value)
    replacement = withdrawn_standards().get(offered)
    if replacement:
        return Verdict(NEEDS_REVIEW, f"{offered} withdrawn, replaced by {replacement}; engineer to confirm")
    return Verdict(NEEDS_REVIEW, "different standard; 'or approved equal' requires engineer judgement")
