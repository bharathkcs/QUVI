"""Verdict engine for A4 (BR-30..BR-33). Pure functions, fully deterministic."""
from __future__ import annotations
from typing import Any

import math
import re

from app.config import load_yaml
from app.rules.checks import CheckInput, run_check
from app.rules.checks.ip_rating import decide_ip
from app.rules.checks.standard import norm_standard
from app.rules.verdict import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, NOT_ASSESSED, STATUSES, Verdict

__all__ = ["COMPLIES", "DEVIATES", "MISSING", "NEEDS_REVIEW", "NOT_ASSESSED", "STATUSES", "Verdict", "decide",
           "is_not_provided", "ip_rank", "overall"]

# operator -> registered check (A4-10)
OPERATOR_CHECK = {"min": "numeric_min", "max": "numeric_max", "equals": "numeric_equals", "range": "range",
                  "one_of_or_better": "ip_rating", "equals_or_approved_equal": "standard", "standard": "standard"}


def _blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return str(v).strip() == "" or str(v).strip().lower() in {"nan", "none", "null"}


def is_not_provided(text: object) -> bool:
    """BR-31: 'to follow', 'TBD' ... count as missing."""
    if _blank(text):
        return True
    t = re.sub(r"\s+", " ", str(text)).lower()             # a no-break space inside 'to follow' still counts
    return any(p in t for p in load_yaml("enums.yaml")["not_provided_phrases"])


def ip_rank(code: str) -> int | None:
    ranks = load_yaml("enums.yaml")["ip_rating_rank"]
    rank: int | None = ranks.get(re.sub(r"\s+", "", str(code)).upper())
    return rank


def _decide_ip(spec_value: object, sub_value: object) -> Verdict:
    """Kept for callers of the old name; the check lives in `rules/checks/ip_rating.py`."""
    return decide_ip(spec_value, sub_value)


def _norm_standard(s: str) -> str:
    return norm_standard(s)


def decide(operator: str, spec_value: object, spec_unit: str | None, sub_value: object, sub_unit: str | None) -> Verdict:
    """Single entry point used by A4 and by the 360-case dataset test. Dispatches to the check registry."""
    if _blank(sub_value) or is_not_provided(sub_value):
        what = "value not found in submittal" if _blank(sub_value) else f"'{sub_value}' counts as not provided"
        return Verdict(MISSING, what)
    if operator in ("presence", "boolean"):
        return Verdict(COMPLIES, "present")
    name = OPERATOR_CHECK.get(operator)
    if name is None:
        return Verdict(NEEDS_REVIEW, f"unsupported operator '{operator}'")
    verdict = run_check(name, CheckInput(spec_value, spec_unit, sub_value, sub_unit))
    return verdict if verdict is not None else Verdict(NEEDS_REVIEW, f"check '{name}' gave no verdict")


def overall(verdicts: list[str], mandatory: list[bool] | None = None) -> str:
    """Overall submittal status.

    - BR-30 (spec): any MANDATORY clause DEVIATES or MISSING -> REVISE_AND_RESUBMIT. Optional clauses ("preferably")
      never force a resubmittal, because BR-30 names mandatory clauses only.
    - Master plan W3 (mandated amendment of BR-30's "else APPROVED"): APPROVED only if no clause, mandatory or
      optional, is NEEDS_REVIEW / MISSING / DEVIATES / NOT_ASSESSED, i.e. every clause COMPLIES.
    - Everything else (NEEDS_REVIEW, NOT_ASSESSED, an optional clause that DEVIATES or is MISSING) is
      APPROVED_AS_NOTED: the gap is shown to the user, who decides.
    """
    mandatory = mandatory or [True] * len(verdicts)
    if any(v in (DEVIATES, MISSING) and m for v, m in zip(verdicts, mandatory, strict=False)):
        return "REVISE_AND_RESUBMIT"
    if any(v != COMPLIES for v in verdicts):     # W3: APPROVED only when every clause COMPLIES
        return "APPROVED_AS_NOTED"
    return "APPROVED"
