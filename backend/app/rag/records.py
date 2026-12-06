"""Decision records as text (spec 10.2 step 3): every agent output rendered into short
factual sentences so Ask why can cite "the decision record"."""
from __future__ import annotations

import re
from typing import Any

from app.rag.chunking import Chunk
from app.trust.numbers import fmt_inr


def _inr(x: Any) -> str:
    return f"INR {x:,.0f}" if x is not None else "not stated"


def _indian(x: float) -> str:
    s = f"{int(round(x))}"
    head, tail = s[:-3], s[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail]) if parts else tail


AGGREGATE_PREFIXES = ("Bids received:", "Leveling status of each", "Leveled total of each", "Delivery period of each",
                      "Longest quoted", "Shortest quoted", "Price validity of each")


def _weeks(w: Any) -> str:
    return f"{w:g} weeks"


_UNIT_DAYS = {"day": 1, "week": 7, "month": 30}


def _validity_days(v: dict[str, Any]) -> float | None:
    for c in v.get("conditions", []):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(day|week|month)", c["text"]) if c.get("category") == "validity" else None
        if m:
            return float(m.group(1)) * _UNIT_DAYS[m.group(2)]
    return None


def _a3_aggregates(vs: list[dict[str, Any]]) -> list[str]:
    """Cross-vendor facts (counts, each vendor, longest/shortest) so aggregate questions cite one decision record."""
    if not vs:
        return []
    names = [v["vendor"] for v in vs]
    out = [f"Bids received: {len(vs)} ({', '.join(names)})."]
    out.append("Leveling status of each vendor: " + "; ".join(
        f"{v['vendor']} {'comparable' if v.get('leveled_total') is not None else 'not comparable'}" for v in vs) + ".")
    leveled = [v for v in vs if v.get("leveled_total") is not None]
    if leveled:
        out.append("Leveled total of each vendor: " + "; ".join(
            f"{v['vendor']} INR {_indian(v['leveled_total'])}" for v in leveled) + ".")
    timed = [v for v in vs if v.get("delivery_weeks")]
    if timed:
        out.append("Delivery period of each vendor: " + "; ".join(f"{v['vendor']} {_weeks(v['delivery_weeks'])}" for v in timed) + ".")
        lo, hi = min(timed, key=lambda v: v["delivery_weeks"]), max(timed, key=lambda v: v["delivery_weeks"])
        out.append(f"Longest quoted delivery period: {hi['vendor']} at {_weeks(hi['delivery_weeks'])}.")
        out.append(f"Shortest quoted delivery period: {lo['vendor']} at {_weeks(lo['delivery_weeks'])}.")
    days = [(v["vendor"], d) for v in vs if (d := _validity_days(v)) is not None]
    if days:
        vlo, vhi = min(days, key=lambda x: x[1]), max(days, key=lambda x: x[1])
        out.append("Price validity of each vendor: " + "; ".join(f"{n} {d:g} days" for n, d in days) + ".")
        out.append(f"Longest quoted price validity: {vhi[0]} at {vhi[1]:g} days.")
        out.append(f"Shortest quoted price validity: {vlo[0]} at {vlo[1]:g} days.")
    return out


def _a3_vendor_tail(out: list[str], v: dict[str, Any]) -> None:
    """Conditions and delivery sentences shared by comparable and non-comparable vendors."""
    for c in v.get("conditions", []):
        out.append(f"{v['vendor']} {c['category'].replace('_', ' ')}: {c['text']}.")
    if v.get("delivery_weeks"):
        out.append(f"{v['vendor']} delivery {v['delivery_weeks']} weeks from approved drawings.")


def _a3_not_comparable(out: list[str], v: dict[str, Any]) -> None:
    # A3-01..04: not comparable, so never ranked and no leveled total
    why = ", ".join(v.get("block_reasons") or []) or "no total price found"
    gaps = v.get("unpriced_scope") or []
    cur = v.get("quoted_currency") or "INR"
    shown = f" Quoted price {cur} {_indian(v['quoted_total'])} as printed." if v.get("quoted_total") is not None else ""
    out.append(f"{v['vendor']} is not comparable and is not ranked ({why})." + (f" Unpriced scope: {', '.join(gaps)}." if gaps else "") + shown)
    priced = "; ".join(
        f"{x['scope']} excluded, priced at INR {_indian(x['amount'])} ({(x.get('basis') or '').replace('_', ' ')})"
        for x in v.get("adders", [])
        if x.get("amount")
    )
    if priced:
        out.append(f"{v['vendor']} adders: {priced}.")
    excl_b = [x["scope"] for x in v.get("scope_treatment", []) if x["treatment"] in ("excluded", "priced_separately")]
    if excl_b:
        out.append(f"{v['vendor']} excluded: {', '.join(excl_b)}.")
    _a3_vendor_tail(out, v)


def _a3_comparable(out: list[str], v: dict[str, Any]) -> None:
    if v.get("quoted_total") is None:
        return
    adders = (
        "; ".join(
            f"{x['scope']} excluded, added INR {_indian(x['amount'])} ({x['basis'].replace('_', ' ')})"
            for x in v["adders"]
            if x.get("amount")
        )
        or "no excluded items"
    )
    excl = [x["scope"] for x in v.get("scope_treatment", []) if x["treatment"] in ("excluded", "priced_separately")]
    cur = v.get("quoted_currency") or "INR"
    fx = v.get("fx") or {}
    conv = (
        f" Converted at {fx.get('rate')} INR per {fx.get('currency')} (as of {fx.get('as_of') or 'date not stated'})."
        if fx.get("rate")
        else ""
    )
    out.append(
        f"{v['vendor']} quoted price {cur} {_indian(v['quoted_total'])}.{conv} Adders: {adders}. "
        f"Leveled total price including freight, testing and all excluded items: INR {_indian(v['leveled_total'])} "
        f"({fmt_inr(v['leveled_total'])})."
    )
    incl = [x["scope"] for x in v.get("scope_treatment", []) if x["treatment"] == "included"]
    if incl:
        out.append(f"{v['vendor']} includes in its price: {', '.join(incl)}.")
    if v.get("tax_basis") == "incl_gst":
        out.append(f"{v['vendor']} quoted including GST; the leveled total is ex-GST.")
    if excl:
        out.append(f"{v['vendor']} excluded: {', '.join(excl)}.")
    _a3_vendor_tail(out, v)


def _a3_lowest(out: list[str], vs: list[dict[str, Any]]) -> None:
    quoted = [v for v in vs if v.get("quoted_total") is not None and (v.get("quoted_currency") or "INR") == "INR"]
    if quoted:
        low_q = min(quoted, key=lambda v: v["quoted_total"])
        out.append(
            f"Lowest quoted total as printed: {low_q['vendor']} at INR {_indian(low_q['quoted_total'])} ({fmt_inr(low_q['quoted_total'])})."
        )
    leveled = [v for v in vs if v.get("leveled_total") is not None]
    if leveled:
        low_l = min(leveled, key=lambda v: v["leveled_total"])
        out.append(f"Lowest leveled total: {low_l['vendor']} at INR {_indian(low_l['leveled_total'])} ({fmt_inr(low_l['leveled_total'])}).")


def _a3_recommendation(out: list[str], r: dict[str, Any]) -> None:
    rec = r.get("recommended")
    if rec:
        out.append(f"Recommended vendor: {rec['vendor']} at {fmt_inr(rec['leveled_total'])}. Reason: {rec['reason']}.")
    ar = r.get("award_readiness") or {}
    if ar.get("status"):
        items = (ar.get("blockers") or []) + (ar.get("conditions") or [])
        out.append(f"Award readiness: {ar['status'].replace('_', ' ')}." + (f" {' '.join(str(i) for i in items[:5])}" if items else ""))
    for s in r.get("suspicious_content", []):
        out.append(f"Suspicious content in {s['document']} page {s['page']} was flagged and ignored.")


def _render_a3(r: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for v in r.get("vendors", []):
        if v.get("leveled_total") is None:
            _a3_not_comparable(out, v)
        else:
            _a3_comparable(out, v)
    vs = r.get("vendors", [])
    out.extend(_a3_aggregates(vs))
    comp = [v["vendor"] for v in vs if v.get("status", "comparable") == "comparable" and v.get("leveled_total") is not None]
    if comp:
        out.append(f"Comparable vendors (ranked on leveled total): {', '.join(comp)}.")
    _a3_lowest(out, vs)
    _a3_recommendation(out, r)
    return out


def _render_a4(r: dict[str, Any]) -> list[str]:
    out: list[str] = []
    who = f"{r['vendor']} " if r.get("vendor") else ""
    for c in r.get("checks", []):
        out.append(
            f"{who}submittal check {c['req_code']} {c['parameter']}: {c['verdict']}. Spec requires {c['spec']}; "
            f"submittal states {c['submittal'] or 'nothing'}; rule {c['rule']}."
        )
    out.append(f"{who}submittal overall verdict: {r.get('overall')}.")
    for p in r.get("not_in_spec", []):
        out.append(f"The spec has no requirement for {p}; it is not stated in the spec.")
    for p in r.get("not_in_submittal", []):
        out.append(f"The submittal does not state the {p}; it is not stated in the submittal.")
    return out


def _render_a2(r: dict[str, Any]) -> list[str]:
    out = [f"Vendor trust label for {r['vendor']}: {r['label']} ({r['checks_completed_pct']}% of checks completed)."]
    for c in r.get("checks", []):
        src = f"source {c['source_name']}, checked {c['checked_at']}" if c.get("source_name") else "no source"
        out.append(
            f"{r['vendor']} {c['type'].replace('_', ' ')} check: {c['result'].replace('_', ' ')} ({c['evidence'] or 'no evidence'}; {src})."
        )
    for x in r.get("reasons", []):
        out.append(f"{r['vendor']} reason: {x['text']}.")
    return out


def _render_a5(r: dict[str, Any]) -> list[str]:
    w, d = r["weeks"], r["dates"]
    out = [
        f"Delivery range for {r['item_code']} (method {r['method']}): P10 {w['p10']:g} weeks ({d['p10']}), P50 {w['p50']:g} weeks ({d['p50']}), "
        f"P90 {w['p90']:g} weeks ({d['p90']}) after release on {r['release_date']}. There is no exact delivery date; this is a range, not a "
        f"promise."
    ]
    out.extend(f"Lead-time driver for {r['item_code']}: {x['text']}." for x in r.get("drivers", []))
    return out


def _render_a7(r: dict[str, Any]) -> list[str]:
    out = [
        f"Delivery risk for {r['item_code']}: {r['p_late'] * 100:.0f}% chance of missing required-on-site date {r['required_on_site']}; "
        f"arrival P10 {r['arrival']['p10']}, P50 {r['arrival']['p50']}, P90 {r['arrival']['p90']}."
    ]
    out.extend(f"Delivery risk driver for {r['item_code']}: {x['text']}." for x in r.get("drivers", []))
    return out


def _render_a6(r: dict[str, Any]) -> list[str]:
    return [
        f"Watch event at {e['location']}: {e['category'].replace('_', ' ')}, severity {e['severity_final']}, status {e['status']}, "
        f"{e['sources_count']} source(s), first seen {e['first_seen']}. {e['message']}"
        for e in r.get("events", [])
    ]


def _render_a8(r: dict[str, Any]) -> list[str]:
    alts = r.get("alternatives", [])
    out: list[str] = []
    if not alts:
        out.append(f"Alternatives for {r['item_code']}: no verified alternatives in the datasheet library.")
    for x in alts:
        out.append(
            f"Alternative product from datasheet {x['datasheet']}: {x['product']} by {x['manufacturer']}, meets "
            f"{x['requirements_met']} of {x['requirements_total']} requirements."
        )
    return out


_RENDERERS = {"A3": _render_a3, "A4": _render_a4, "A2": _render_a2, "A5": _render_a5, "A7": _render_a7, "A6": _render_a6, "A8": _render_a8}


def render(env: dict[str, Any]) -> list[Chunk]:
    a, r, rid = env["agent"], env["result"], env["run_id"]
    if env.get("status") == "insufficient_data" and not a.startswith("A8"):
        return [
            Chunk(f"rec:{rid}:0", "record", f"{env['summary']} {env.get('handoff_reason') or ''}".strip(), {"agent": a, "run_id": rid, "sentence": 0})
        ]
    meta = {"agent": a, "run_id": rid}
    renderer = next((fn for prefix, fn in _RENDERERS.items() if a.startswith(prefix)), None)
    out = renderer(r) if renderer else []
    return [Chunk(f"rec:{rid}:{i}", "record", s, {**meta, "sentence": i}) for i, s in enumerate(out)]
