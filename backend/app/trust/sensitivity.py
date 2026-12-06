"""X-07 sensitivity check: "can this missing fact change the winner?" (IMPROVEMENT_PLAN section 3).

For an unknown or unpriced item, the subject's total is evaluated at the low and the high end of its
plausible range while every other total stays fixed. If the winner differs between the two ends the
fact is DECISION_SENSITIVE and must be clarified before award; otherwise the message says why it
cannot matter, with the margin. `high=None` means the range is unbounded above (nobody priced it).

Generic (vendor, item, totals): A3 uses it today; A2 (unverified credential) and A7 (unknown PO date)
can call it with their own totals. Pure arithmetic, nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

from app.trust.numbers import fmt_inr

DECISION_SENSITIVE, NOT_SENSITIVE = "DECISION_SENSITIVE", "NOT_SENSITIVE"


def _winner(totals: dict[str, float]) -> str | None:
    return min(totals, key=lambda k: (totals[k], k)) if totals else None


def winner_sensitivity(others: dict[str, float], subject: str, low: float, high: float | None, item: str) -> dict[str, Any]:
    """others: every other ranked candidate's total (subject excluded). low/high: the subject's total at both
    ends of the plausible range for `item`."""
    at_low = _winner({**others, subject: low})
    at_high = _winner({**others, subject: high}) if high is not None else _winner(others)
    best_other = min(others.values()) if others else None
    sensitive = at_low != at_high
    out: dict[str, Any] = {"vendor": subject, "item": item, "low": low, "high": high, "winner_at_low": at_low, "winner_at_high": at_high,
           "status": DECISION_SENSITIVE if sensitive else NOT_SENSITIVE}
    if sensitive:
        out["message"] = f"Ask {subject} to price {item} before award: it can change the winner."
        out["margin"] = round(best_other - low, 2) if best_other is not None else None
    elif best_other is None:
        out["message"] = f"{item} for {subject} cannot change the winner (no other comparable bid)."
        out["margin"] = None
    elif at_low == subject:                         # subject wins at both ends
        worst = high if high is not None else low
        out["margin"] = round(best_other - worst, 2)
        out["message"] = f"Missing {item} cannot change the winner ({subject} still wins by at least {fmt_inr(out['margin'])})."
    else:
        out["margin"] = round(low - best_other, 2)
        out["message"] = f"Missing {item} cannot change the winner ({subject} still loses by at least {fmt_inr(out['margin'])})."
    return out
