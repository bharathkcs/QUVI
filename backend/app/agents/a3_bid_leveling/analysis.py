"""A3 analysis after extraction (IMPROVEMENT_PLAN A3-06, A3-07, A3-08, A3-12, A3-14, X-07).

- `boq_rows`            BOQ line items vs the RFQ BOQ: qty / unit check with pint, quantity normalisation, arithmetic
                        and duplicate checks (one vendor).
- `peer_anomalies`      line price > 3x or < 0.33x the peer median, plus the robust-z screen `detect_line_anomalies`.
- `recommendation`      winner, tie band (within 1%: chosen on delivery and risk), gap as an absolute value in words.
- `sensitivity_checks`  X-07 for every unpriced gap, plug and unknown tax basis.
- `award_readiness`     READY / READY_WITH_CONDITIONS / NOT_READY with the blockers and conditions listed.

All numbers come from rules; nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

import re
import statistics

from rapidfuzz import fuzz

from app.rules.leveling_commercial import BoqLine, arithmetic_ok, qty_check
from app.rules.leveling_rules import detect_line_anomalies
from app.trust.citations import computation_source, source_for_line
from app.trust.numbers import fmt_inr
from app.trust.sensitivity import DECISION_SENSITIVE, winner_sensitivity

HIGH_RATIO, LOW_RATIO = 3.0, 0.33          # A3-07: line price vs peer median
MIN_PEERS = 2
RFQ_MATCH_SCORE = 85
BLOCKING_REVIEW = {"LOW_OCR", "TOTAL_MISMATCH", "UNIT_NOT_CONVERTIBLE", "TOTAL_UNVERIFIED", "DISAGREEMENT"}
BLOCKING_ANOMALY = {"arithmetic_error", "too_low"}


def step(kind: str, label: str, amount: float | None, running: float | None, *, computed: bool = False,
         source_ids: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    """One waterfall bar (A3-12): `amount` is the change, `running_total` the total after it."""
    return {"step": kind, "label": label, "amount": amount, "running_total": running, "computed": computed,
            "source_ids": source_ids or [], **extra}


def anomaly(scope: str, flag: str, detail: str, amount: float | None, sid: str | None) -> dict[str, Any]:
    return {"scope": scope, "description": scope, "flag": flag, "detail": detail, "amount": amount, "source_ids": [sid] if sid else []}


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def match_rfq(b: BoqLine, rfq: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rfq:
        return None
    for it in rfq:
        if it.get("item_no") is not None and b.item_no == it["item_no"]:
            return it
    best = max(rfq, key=lambda it: fuzz.token_set_ratio(_key(b.description), _key(it["item"])))
    return best if fuzz.token_set_ratio(_key(b.description), _key(best["item"])) >= RFQ_MATCH_SCORE else None


def boq_rows(vb: Any, rfq: list[dict[str, Any]], book: Any, fx: float) -> dict[str, Any]:
    """Per-vendor BOQ analysis -> {"rows", "anomalies", "adjustments", "review"} (amounts in INR)."""
    rows, anomalies, adjustments, review, seen = [], [], [], set(), set()
    for b, ln in vb.boq:
        sid = book.add(source_for_line("", vb.doc, ln, value=b.amount))
        it = match_rfq(b, rfq)
        key, rate = (_key(it["item"]), None) if it else (f"{_key(b.description)}|{b.unit}", b.rate)
        if it:
            status, rfq_in_vendor = qty_check(b.qty, b.unit, it["qty"], it["unit"])
            if status == "not_convertible":
                anomalies.append(anomaly(b.description, "unit_not_convertible",
                                         f"quoted in '{b.unit}', the RFQ asks for {it['qty']:g} {it['unit']}", b.amount, sid))
                review.add("UNIT_NOT_CONVERTIBLE")
            else:
                rate = b.rate * rfq_in_vendor / float(it["qty"])            # price per RFQ unit
                if status == "mismatch":
                    delta = b.rate * (rfq_in_vendor - b.qty) * fx
                    anomalies.append(anomaly(b.description, "quantity_mismatch",
                                             f"quoted {b.qty:g} {b.unit}, the RFQ asks for {it['qty']:g} {it['unit']}", b.amount, sid))
                    csid = book.add(computation_source(
                        f"'{b.description}': unit price x (RFQ qty - quoted qty) = {b.rate:g} x ({rfq_in_vendor:g} - {b.qty:g})",
                        [{"vendor": vb.name, "unit_price": b.rate, "quoted_qty": b.qty, "rfq_qty": it["qty"], "rfq_unit": it["unit"],
                          "source_id": sid}]))
                    adjustments.append({"scope": b.description, "amount": delta, "source_ids": [csid]})
        if not arithmetic_ok(b):
            anomalies.append(anomaly(b.description, "arithmetic_error",
                                     f"{b.qty:g} x {fmt_inr(b.rate)} = {fmt_inr(b.qty * b.rate)}, printed {fmt_inr(b.amount)}", b.amount, sid))
        if (key, b.amount) in seen:
            anomalies.append(anomaly(b.description, "duplicate_line", "the same line and amount appear twice", b.amount, sid))
        seen.add((key, b.amount))
        rows.append({"vendor": vb.name, "key": key, "rate": rate * fx if rate is not None else None, "amount": b.amount * fx,
                     "description": b.description, "sid": sid})
    return {"rows": rows, "anomalies": anomalies, "adjustments": adjustments, "review": review}


def _ratio_flag(value: float, peers: list[float]) -> tuple[str, float] | None:
    if len(peers) < MIN_PEERS or value <= 0:
        return None
    med = float(statistics.median(peers))
    if med <= 0:
        return None
    if value > HIGH_RATIO * med:
        return "too_high", med
    if value < LOW_RATIO * med:
        return "too_low", med
    return None


def peer_anomalies(
    rows: list[dict[str, Any]], scope_amounts: dict[str, dict[str, float]], scope_desc: dict[str, str]
) -> dict[str, list[dict[str, Any]]]:
    """Cross-vendor checks. rows: every vendor's BOQ rows; scope_amounts: {scope code: {vendor: vendor-stated INR}}."""
    out: dict[str, list[dict[str, Any]]] = {}
    first: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        if r["rate"] is not None:
            first.setdefault((r["key"], r["vendor"]), r)
    for (key, vendor), r in first.items():
        peers = [p["rate"] for (k, v), p in first.items() if k == key and v != vendor]
        hit = _ratio_flag(r["rate"], peers)
        if hit:
            out.setdefault(vendor, []).append(
                anomaly(
                    r["description"],
                    hit[0],
                    f"unit price {fmt_inr(r['rate'])} vs peer median "
                    f"{fmt_inr(hit[1])}" + (" (possible missing scope)" if hit[0] == "too_low" else ""),
                    r["amount"],
                    r["sid"],
                )
            )
    z_rows = [
        {"line_id": f"{v}\u0000{k}", "vendor": v, "scope_item": k, "spec_quantity": None, "quoted_quantity": 1, "unit_price": r["rate"]}
        for (k, v), r in first.items()
    ]
    for line_id, flag in detect_line_anomalies(z_rows).items():  # robust-z screen (BR-24), needs >= 3 peers
        vendor, key = line_id.split("\u0000")
        r = first[(key, vendor)]
        if not any(a["description"] == r["description"] and a["flag"] == flag for a in out.get(vendor, [])):
            out.setdefault(vendor, []).append(anomaly(r["description"], flag, "unit price outside the peer range (robust z)", r["amount"], r["sid"]))
    for code, by_vendor in scope_amounts.items():
        for vendor, amt in by_vendor.items():
            hit = _ratio_flag(amt, [a for v, a in by_vendor.items() if v != vendor])
            if hit:
                out.setdefault(vendor, []).append(anomaly(scope_desc[code], hit[0], f"{fmt_inr(amt)} vs peer median {fmt_inr(hit[1])}", amt, None))
    return out


# ---------------------------------------------------------------- recommendation (A3-08)
def _factors(win: dict[str, Any], others: list[dict[str, Any]]) -> list[str]:
    out = []
    for o in others:
        if win.get("delivery_weeks") is not None or o.get("delivery_weeks") is not None:
            out.append(
                f"delivery {win.get('delivery_weeks') or 'not stated'} weeks vs {o.get('delivery_weeks') or 'not stated'} weeks for {o['name']}"
            )
        if win.get("validity_days") is not None or o.get("validity_days") is not None:
            out.append(f"validity {win.get('validity_days') or 'not stated'} days vs {o.get('validity_days') or 'not stated'} days for {o['name']}")
    return out


def _tie_text(win: dict[str, Any], rival: dict[str, Any], tie_band_pct: float) -> tuple[str, str]:
    """(gap text, buyer-decision line) for a close call: both totals, absolute gap in words, delivery difference."""
    gap = abs(win["leveled_total"] - rival["leveled_total"])
    both = f"{win['name']} {fmt_inr(win['leveled_total'])} vs {rival['name']} {fmt_inr(rival['leveled_total'])}"
    dw, rw = win.get("delivery_weeks"), rival.get("delivery_weeks")
    weeks = abs(dw - rw) if dw is not None and rw is not None else None
    if win["leveled_total"] <= rival["leveled_total"]:
        speed = f"; {rival['name']} is {weeks:g} weeks faster" if weeks and rw is not None and dw is not None and rw < dw else ""
        text = f"Tie within {tie_band_pct:g}%: {both}; {win['name']} is {fmt_inr(gap)} cheaper{speed}."
    else:
        text = f"Tie within {tie_band_pct:g}%: {both}; {win['name']} is {fmt_inr(gap)} more expensive but {weeks:g} weeks faster."
    cheaper = rival if win["leveled_total"] > rival["leveled_total"] else win
    buyer = f"buyer decides: price gap {fmt_inr(gap)} ({cheaper['name']} cheaper) vs " + (
        f"{weeks:g} weeks faster delivery" if weeks else "delivery difference not stated"
    )
    return text, buyer


def recommendation(ranked: list[dict[str, Any]], tie_band_pct: float) -> dict[str, Any]:
    """Winner fields for `result.recommended`: gap always an absolute value, direction in words."""
    win = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None
    cheapest = min(ranked, key=lambda r: r["leveled_total"])
    band = [r for r in ranked if r["leveled_total"] <= cheapest["leveled_total"] * (1 + tie_band_pct / 100)]
    tie = len(band) > 1
    others = [b for b in band if b is not win]
    out = {
        "vendor": win["name"],
        "leveled_total": win["leveled_total"],
        "tie_band": tie,
        "tie_break_factors": _factors(win, others) if tie else [],
        "tie_totals": [],
        "buyer_decision": "",
    }
    if runner is None:
        out.update({"runner_up_gap_pct": None, "runner_up_gap_abs": None, "gap_direction": None, "gap_text": ""})
        return out
    diff = runner["leveled_total"] - win["leveled_total"]
    gap_abs = abs(diff)
    pct = round(gap_abs / win["leveled_total"] * 100, 1)
    direction = "cheaper" if diff >= 0 else "more expensive"
    text = f"{win['name']} is {fmt_inr(gap_abs)} ({pct}%) {direction} than {runner['name']}"
    out.update({"runner_up_gap_pct": pct, "runner_up_gap_abs": round(gap_abs, 2), "gap_direction": direction, "gap_text": text + "."})
    if tie:
        rival = min(others, key=lambda r: abs(r["leveled_total"] - win["leveled_total"]) if r is not win else 0) if others else runner
        out["gap_text"], out["buyer_decision"] = _tie_text(win, rival, tie_band_pct)
        out["tie_totals"] = [
            {"vendor": b["name"], "leveled_total": b["leveled_total"], "delivery_weeks": b.get("delivery_weeks")}
            for b in sorted(band, key=lambda r: (r["leveled_total"], str(r["name"])))
        ]
    return out


# ---------------------------------------------------------------- X-07 sensitivity
def sensitivity_checks(ctx: list[dict[str, Any]], ranked_totals: dict[str, float], any_tax_stated: bool) -> list[dict[str, Any]]:
    """ctx entries: {"name", "status", "lower", "upper" (None = unbounded), "gaps", "plugs", "tax_unknown", "leveled"}."""
    out = []
    for c in ctx:
        others = {k: v for k, v in ranked_totals.items() if k != c["name"]}
        if c["gaps"] and c.get("lower") is not None:
            out.append(winner_sensitivity(others, c["name"], c["lower"], c.get("upper"), " and ".join(c["gaps"])))
        if c["status"] != "comparable" or c["name"] not in ranked_totals:
            continue
        for p in c["plugs"]:
            low = c["leveled"] - p["amount"] + (p.get("low") or 0.0)
            high = c["leveled"] - p["amount"] + (p["high"] if p.get("high") is not None else p["amount"])
            out.append(winner_sensitivity(others, c["name"], low, high, p["scope"]))
        if c["tax_unknown"] and any_tax_stated:
            low = c["leveled"] - c["tax_base"] + c["tax_base"] / (1 + c["tax_rate"])
            s = winner_sensitivity(others, c["name"], low, c["leveled"], "tax basis")
            s["message"] = (
                f"Ask {c['name']} whether the price includes GST before award: at {c['tax_rate'] * 100:g}% included it can change the winner."
                if s["status"] == DECISION_SENSITIVE
                else s["message"]
            )
            out.append(s)
    return out


# ---------------------------------------------------------------- A3-14 award readiness
def award_readiness(
    rec: dict[str, Any] | None,
    vendors: list[dict[str, Any]],
    sens: list[dict[str, Any]],
    clar: list[str],
    collusion: list[dict[str, Any]],
    trust_labels: dict[str, str],
) -> dict[str, Any]:
    if rec is None:
        return {"status": "NOT_READY", "blockers": ["No comparable bid with a verified total price; nothing can be awarded yet."], "conditions": []}
    w = rec["vendor"]
    wv = next(v for v in vendors if v["vendor"] == w)
    sensitive = [s["message"] for s in sens if s["status"] == DECISION_SENSITIVE]
    blockers = [] if rec.get("tie_band") else list(sensitive)      # ADR 0007: a tie is already the buyer's call
    blockers += [f"{w}: {flag.replace('_', ' ').lower()} on the winning bid needs review" for flag in wv.get("review", []) if flag in BLOCKING_REVIEW]
    blockers += [
        f"{w}: {a['flag'].replace('_', ' ')} on '{a['scope']}' ({a['detail']})" for a in wv.get("anomalies", []) if a["flag"] in BLOCKING_ANOMALY
    ]
    conds = [q for q in clar if q.startswith(f"{w}:")]
    if rec.get("tie_band"):
        conds += [f"Close call, sensitive to assumptions: {m}" for m in sensitive]
        conds.append(f"Within the tie band: {rec['gap_text']} ({rec.get('buyer_decision') or 'buyer decides'})")
    conds += [
        f"{w}: {a['flag'].replace('_', ' ')} on '{a['scope']}' ({a['detail']})" for a in wv.get("anomalies", []) if a["flag"] not in BLOCKING_ANOMALY
    ]
    conds += [f"{w}: {flag.replace('_', ' ').lower()}" for flag in wv.get("review", []) if flag not in BLOCKING_REVIEW]
    conds += [
        f"Collusion screen flagged {' and '.join(p['vendors'])} ({', '.join(s['type'] for s in p['signals'])}); review before award."
        for p in collusion
        if w in p["vendors"]
    ]
    conds += [
        f"{w}: confirm '{a['scope']}' (plugged at {a['basis'].replace('_', ' ')})"
        for a in wv.get("adders", [])
        if a.get("basis") in ("peer_median", "allowance")
    ]
    if trust_labels.get(w) in (None, "UNVERIFIED"):
        conds.append(f"Vendor trust (A2) not yet checked for {w}.")
    status = "NOT_READY" if blockers else "READY_WITH_CONDITIONS" if conds else "READY"
    return {"status": status, "blockers": blockers, "conditions": list(dict.fromkeys(conds))}
