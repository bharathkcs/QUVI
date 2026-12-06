"""Clause statuses and the Verdict record shared by the A4 rules and the check registry (A4-01, A4-10)."""
from __future__ import annotations

from dataclasses import dataclass

COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW = "COMPLIES", "DEVIATES", "MISSING", "NEEDS_REVIEW"
NOT_ASSESSED = "NOT_ASSESSED"
STATUSES = (COMPLIES, DEVIATES, MISSING, NOT_ASSESSED, NEEDS_REVIEW)


@dataclass
class Verdict:
    verdict: str
    rule: str
