"""A3 recommendation text helpers: watch items, reason, narrative parts and the numbers the narrative may cite."""
from __future__ import annotations
from typing import Any

from app.trust.numbers import fmt_inr


def watch_items(wv: dict[str, Any]) -> list[str]:
    """Conditions of the winning vendor worth the buyer's attention."""
    watch = []
    for c in wv["conditions"]:
        if c["category"] == "validity" and "(short)" in c["text"]:
            watch.append(f"{wv['validity_days']}-day validity")
        if c["category"] == "price_escalation":
            watch.append("price-variation clause")
        if c["category"] == "warranty" and "below" in c["text"]:
            watch.append("warranty below spec")
        if c["category"] == "payment_terms" and "advance" in c["text"]:
            watch.append(c["text"])
    return watch


def recommendation_reason(base: dict[str, Any], tie_pct: Any, win: dict[str, Any], trust_labels: dict[str, str], watch: list[str]) -> str:
    lead = f"within {tie_pct:g}%: buyer decides; {base['buyer_decision']}" if base["tie_band"] else "Lowest leveled price"
    reason = lead + (f"; watch {' and '.join(watch)}" if watch else "")
    if win["name"] and trust_labels.get(win["name"]) is None:
        reason += ". Vendor trust not yet checked"
    return reason


def _first_sentence(base: dict[str, Any], win: dict[str, Any]) -> str:
    if base["tie_band"]:
        return str(base["gap_text"]) + " The buyer decides this close call."
    gap = base["runner_up_gap_pct"]
    return f"{win['name']} has the lowest leveled price at {fmt_inr(win['leveled_total'])}" + (
        f", {gap}% below the next bid." if gap is not None else "."
    )


def _other_vendor_sentence(v: dict[str, Any]) -> str:
    add = sum(a["amount"] or 0 for a in v["adders"])
    return f"{v['vendor']} quoted {fmt_inr(v['quoted_total'])}" + (
        f" and is {fmt_inr(v['leveled_total'])} after adding {fmt_inr(add)} of excluded items."
        if add
        else f", leveled at {fmt_inr(v['leveled_total'])}."
    )


def narrative_parts(base: dict[str, Any], win: dict[str, Any], vendors_out: list[dict[str, Any]], watch: list[str]) -> list[str]:
    parts = [_first_sentence(base, win)]
    for v in vendors_out:
        if v["vendor"] == win["name"] or v["leveled_total"] is None:
            continue
        parts.append(_other_vendor_sentence(v))
    if watch:
        parts.append("Watch: " + ", ".join(watch) + ".")
    return parts


def allowed_numbers(base: dict[str, Any], tie_pct: Any, win: dict[str, Any], ranked: list[dict[str, Any]],
                    vendors_out: list[dict[str, Any]]) -> list[float]:
    """Every number the computed narrative is allowed to contain (numeric verifier, 12.3)."""
    gap = base["runner_up_gap_pct"]
    weeks = [float(r["delivery_weeks"]) for r in ranked if r.get("delivery_weeks") is not None]
    return (
        [gap or 0.0, float(tie_pct), float(win["leveled_total"]), float(base.get("runner_up_gap_abs") or 0.0)]
        + weeks
        + [abs(a - b) for a in weeks for b in weeks]
        + [float(v["quoted_total"]) for v in vendors_out if v["quoted_total"]]
        + [float(v["leveled_total"]) for v in vendors_out if v["leveled_total"]]
        + [sum(a["amount"] or 0 for a in v["adders"]) for v in vendors_out]
        + [float(v["validity_days"]) for v in vendors_out if v["validity_days"]]
    )
