"""A5-02 vendor slip shift (empirical Bayes) and A5-06 seasonal rules."""
from __future__ import annotations
from typing import Any

import math
from datetime import date

from app.config import load_yaml

SHRINK_K = 2                    # pseudo-orders: a vendor with n orders gets weight n / (n + 5) on its own history
MIN_VENDOR_ORDERS = 3           # below this the category value is used, and the output says so
VENDOR_TAU = 0.10               # vendor-to-vendor sd of log(actual/quote): the part of the category mean a vendor's own record cannot yet replace
Z_80 = 1.2816                   # standard-normal quantile for the P10/P90 tails of an 80% interval


def category_log_means(card: dict[str, Any] | None = None) -> dict[str, float]:
    """Mean log(actual/quote) per category: from the model card when it carries them, else the dev data."""
    if card and card.get("baseline_shift", {}).get("category_log_means"):
        return dict(card["baseline_shift"]["category_log_means"])
    from app.ml.lead_time_conformal import dev_category_log_means
    return dev_category_log_means()


def vendor_slip_shift(history: list[dict[str, Any]] | None, category_mean: float, vendor: str | None, k: int = SHRINK_K) -> dict[str, Any]:
    """log(actual/quoted) per vendor, shrunk toward the category mean: w*vendor_mean + (1-w)*category_mean, w = n/(n+k).
    With fewer than MIN_VENDOR_ORDERS orders the category value is used and the text says so (never silent)."""
    rows = [h for h in (history or []) if (h.get("quoted_weeks") or 0) > 0 and (h.get("actual_weeks") or 0) > 0]
    n = len(rows)
    who = vendor or "this vendor"
    if n < MIN_VENDOR_ORDERS:
        return {"vendor": vendor, "n": n, "vendor_log_mean": None, "weight": 0.0, "log_shift": category_mean,
                "delta_vs_category": 0.0, "shift_se": 0.0,
                "text": f"Category value used: little history for this vendor ({n} past order{'s' if n != 1 else ''}, need {MIN_VENDOR_ORDERS})."}
    logs = [math.log(h["actual_weeks"] / h["quoted_weeks"]) for h in rows]
    vm = sum(logs) / n
    sd = math.sqrt(sum((x - vm) ** 2 for x in logs) / (n - 1))
    w = n / (n + k)
    shift = w * vm + (1 - w) * category_mean
    pct = (math.exp(shift - category_mean) - 1) * 100
    return {"vendor": vendor, "n": n, "vendor_log_mean": vm, "weight": w, "log_shift": shift, "delta_vs_category": shift - category_mean,
            "shift_se": math.sqrt((w * sd) ** 2 / n + ((1 - w) * VENDOR_TAU) ** 2),
            "text": f"{who} delivered {abs(pct):.0f}% {'later' if pct >= 0 else 'earlier'} than the category average on {n} past "
                    f"orders (weighted {w:.0%} toward its own record)."}


def widen_for_shift(weeks: dict[str, float], shift_se: float) -> dict[str, float]:
    """The vendor shift is itself an estimate: add its sampling error to each tail in quadrature (log space), so the
    P10-P90 band keeps its coverage when a noisy shift moves it. P50 is unchanged; no shift (se 0) changes nothing."""
    if shift_se <= 0 or weeks["p50"] <= 0:
        return weeks
    extra = (Z_80 * shift_se) ** 2
    lo = math.sqrt(math.log(weeks["p50"] / weeks["p10"]) ** 2 + extra) if weeks["p10"] > 0 else None
    hi = math.sqrt(math.log(weeks["p90"] / weeks["p50"]) ** 2 + extra)
    return {"p10": weeks["p50"] * math.exp(-lo) if lo is not None else weeks["p10"], "p50": weeks["p50"],
            "p90": weeks["p50"] * math.exp(hi)}


def _md(s: str) -> tuple[int, int]:
    m, d = s.split("-")
    return int(m), int(d)


def _in_window(day: date, start: str, end: str) -> bool:
    k, a, b = (day.month, day.day), _md(start), _md(end)
    return a <= k <= b if a <= b else (k >= a or k <= b)          # windows may wrap the year end


def seasonal_shifts(region: str | None, completion: date | None = None, arrival: date | None = None) -> list[dict[str, Any]]:
    """Rules whose window contains the relevant date (completion for fabrication, arrival for transport)."""
    out = []
    for r in load_yaml("seasonal_rules.yaml").get("rules", []):
        if region not in r.get("regions", []):
            continue
        day = completion if r["applies_to"] == "fabrication" else (arrival or completion)
        if day is None or not _in_window(day, r["window"]["start"], r["window"]["end"]):
            continue
        out.append({"id": r["id"], "label": r["label"], "applies_to": r["applies_to"], "shift_days": float(r["shift_days"]),
                    "date_checked": day.isoformat(), "window": f"{r['window']['start']}..{r['window']['end']}", "source": r["source"]})
    return out
