"""Deterministic rules for A3 Bid Leveling: clause classification, amount
parsing, adders (BR-20), anomalies (BR-24) and ranking (BR-21).

The spec has an LLM extract clauses and these rules compute everything
numeric. Until the LLM layer exists, `classify_clause` is the extractor; it
is evaluated against datasets/bid_clauses (see tests/test_a3_datasets.py)."""
from __future__ import annotations
from typing import Any

import re
import statistics
from dataclasses import dataclass
from functools import lru_cache

import numpy as np


INCLUSION, EXCLUSION, CONDITION, NEUTRAL = "INCLUSION", "EXCLUSION", "CONDITION", "NEUTRAL"

# amount with an explicit currency marker only (avoids picking up "15 kV, 25 kA")
# 'RS232' / 'RS-485' are serial ports, not rupees (seen on real generator quotes)
# 'INR' / 'Rs' must start a word ('Transformers, PO Box 535' is not rupees) and the amount must start with a digit
_MONEY = re.compile(r"(?:(?<![A-Za-z])(?:INR|Rs\.?(?!-?(?:232|422|423|485)\b))|₹)\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(crores?|cr|lakhs?|lac))?",
                    re.I)


def money_amounts(text: str) -> list[float]:
    out = []
    for m in _MONEY.finditer(text):
        raw = m.group(1).replace(",", "")
        if not raw or raw == ".":
            continue
        val = float(raw)
        if m.group(2):
            val *= {"cr": 1e7, "crore": 1e7, "crores": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5}[m.group(2).lower()]
        out.append(val)
    return out


# ---------------------------------------------------------------- totals, alternates, currency (A3-02..04)
def _label_rx(groups: dict[str, list[str]]) -> re.Pattern[str]:
    """Whole-word alternation over every language's labels (longest first); spaces match any run of
    whitespace and a hyphen may be printed or not ("sub-total" / "sub total")."""
    words = sorted({w for ws in (groups or {}).values() for w in (ws or [])}, key=len, reverse=True)
    body = "|".join(re.escape(w).replace(r"\ ", r"\s*").replace(r"\-", r"[-\s]?") for w in words)
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)", re.I)


@lru_cache(maxsize=1)
def _labels() -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    """A3-02: multilingual total / grand-total / not-total labels from config/leveling_labels.yaml."""
    from app.config import load_yaml
    y = load_yaml("leveling_labels.yaml")
    return _label_rx(y["total_labels"]), _label_rx(y["grand_total_labels"]), _label_rx(y["not_total_labels"])


_ALTERNATE = re.compile(r"\b(alternate|alternative|alt\b\.?|option(al)?|in lieu|deduct(ion)?)(?!\w)", re.I)
# Currencies a bid may be priced in (ISO 4217 codes seen in procurement); INR is handled by `_MONEY` above.
ISO_CURRENCIES = ("USD", "EUR", "GBP", "AED", "SAR", "QAR", "KWD", "OMR", "BHD", "CHF", "SGD", "JPY", "AUD", "CAD", "NZD", "CNY",
                  "HKD", "KRW", "MYR", "THB", "IDR", "ZAR", "TRY", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "BRL", "MXN", "TWD")
_SYMBOL_CODE = {"$": "USD", "us$": "USD", "s$": "SGD", "€": "EUR", "£": "GBP"}
_CODES_RX = "|".join(ISO_CURRENCIES)
# an amount: 1'234'567.50 / 1 234 567,50 (grouped by apostrophe or space) or 1,234,567.50 / 1.234.567,50
_AMT = r"\d{1,3}(?:[' \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?(?![\d])|\d(?:[\d.,]*\d)?"
_FOREIGN_AMOUNT = re.compile(rf"(?<![A-Za-z])({_CODES_RX}|US\$|S\$|\$|€|£)\s*({_AMT})(?:\s*(million|mn)\b)?", re.I)
_CURRENCY_MARKERS = [(c, re.compile(rf"(?<![A-Za-z]){c}\s*\d", re.I)) for c in ISO_CURRENCIES] + [
    ("USD", re.compile(r"(?:US\$|\$)\s*\d")), ("EUR", re.compile(r"€\s*\d")), ("GBP", re.compile(r"£\s*\d")), ("INR", _MONEY)]


def is_total_line(text: str) -> bool:
    """A line that labels itself as the bid total (and is not a guarantee, sub-total, advance ...)."""
    total, _, not_total = _labels()
    return bool(total.search(text)) and not not_total.search(text)


def is_subtotal_line(text: str) -> bool:
    return bool(re.search(r"(?<!\w)(sub[-\s]?total|उप[-\s]?योग|துணை மொத்தம்)(?!\w)", text, re.I))


def is_not_total(text: str) -> bool:
    return bool(_labels()[2].search(text))


def is_grand_total(text: str) -> bool:
    return bool(_labels()[1].search(text))


def has_alternate(text: str) -> bool:
    """Alternate / optional / deduct offers are listed but never summed into the total."""
    return bool(_ALTERNATE.search(text))


# a currency named without an amount, as in a table header or title cell ("Price schedule - GBP", "Amount (INR)")
_CURRENCY_NAMES = [(c, re.compile(rf"(?<![A-Za-z]){c}(?![A-Za-z])")) for c in ISO_CURRENCIES] + [
    ("USD", re.compile(r"(?<![A-Za-z])US\$|\$")), ("EUR", re.compile("€")), ("GBP", re.compile("£")),
    ("INR", re.compile(r"(?<![A-Za-z])(?:INR|Rs\.?)(?![A-Za-z])|₹"))]


def detect_currencies(text: str, amount_required: bool = True) -> set[str]:
    """Currency codes on a line. By default only codes printed with an amount count (priced lines, A3-04); with
    `amount_required=False` a bare code or symbol counts too (header / title cells)."""
    markers = _CURRENCY_MARKERS if amount_required else _CURRENCY_NAMES
    return {code for code, rx in markers if rx.search(text)}


def _plain_number(raw: str) -> float:
    """'457,380.00', '457.380,00' (European), '1,234,567' and '1.234.567' read as intended. When both '.' and ','
    appear the later one is the decimal mark. With a single separator kind, a 1-2 digit tail is a decimal and a
    3-digit tail (or a repeated separator) is a thousands group, so 'EUR 1.234' reads as 1234 (documented guess)."""
    raw = re.sub(r"['   ]", "", raw)
    dot, comma = raw.rfind("."), raw.rfind(",")
    last = max(dot, comma)
    if last < 0:
        return float(raw)
    tail = raw[last + 1:]
    mixed = dot >= 0 and comma >= 0
    if (len(tail) == 3 and not mixed) or (not mixed and raw.count(raw[last]) > 1):
        return float(re.sub(r"[.,]", "", raw))
    return float(re.sub(r"[.,]", "", raw[:last]) + "." + tail)


def priced_amounts(text: str) -> list[tuple[float, str]]:
    """Every currency amount on a line with its currency code (A3-04): INR via `money_amounts`, plus USD/EUR/GBP."""
    out = [(v, "INR") for v in money_amounts(text)]
    for m in _FOREIGN_AMOUNT.finditer(text):
        val = _plain_number(m.group(2))
        if m.group(3):
            val *= 1e6
        out.append((val, _SYMBOL_CODE.get(m.group(1).lower(), m.group(1).upper())))
    return out


# ---------------------------------------------------------------- categories
# Order matters: the first matching category wins.
_CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "boilerplate",
        re.compile(
            r"\b(thank you|thank\b|pleased to (quote|submit)|enquiry|inquiry|regards|appreciate|look forward|contact the undersigned|valued order)\b",
            re.I,
        ),
    ),
    ("warranty", re.compile(r"\b(warranty|(?<!bank )guarantee)\b", re.I)),
    ("price_validity", re.compile(r"\b(valid|validity|open for acceptance|lapses)\b", re.I)),
    (
        "price_escalation",
        re.compile(
            r"\b(price variation|variation as per|escalation|prices? (are |is )?(firm|fixed)|firm (and fixed )?(till|until)|ieema|adjusted per)\b",
            re.I,
        ),
    ),
    ("payment_terms", re.compile(r"\b(payment|proforma)\b|(?<!receipt of )(?<!receipt of the )\badvance\b", re.I)),
    (
        "technical_deviation",
        re.compile(r"\b(deviations?|standard design|based on our|exception to clause|differs from clause|in-house standard)\b", re.I),
    ),
    ("taxes", re.compile(r"\b(gst|taxes|tax|duties|vat)\b", re.I)),
    ("insurance", re.compile(r"\binsurance\b", re.I)),
    ("training", re.compile(r"\btraining\b", re.I)),
    ("civil_works", re.compile(r"\b(civil works?|civil foundations?|trench\w*|foundations?|excavation)\b", re.I)),
    ("spares", re.compile(r"\bspares?\b|\bspare parts\b", re.I)),
    ("fat", re.compile(r"\b(factory acceptance|fat)\b", re.I)),
    # a delivery period ("Ex-works despatch 28 weeks ...") is a term, not a freight inclusion or exclusion
    ("delivery", re.compile(r"\b(?:despatch|dispatch|delivery|lead time|shipment)\b[^.]{0,60}\b\d+\s*(?:weeks?|wks?|days?)\b|"
                            r"\b\d+\s*(?:weeks?|wks?)\b[^.]{0,40}\b(?:despatch|dispatch|delivery)\b", re.I)),
    (
        "freight",
        re.compile(
            r"\b(freight|transport\w*|carriage|ex-?works|for site|logistics|unloading|offloading|shifting at site|"
            r"delivery to (the )?(job|project )?site|delivered (at|to) site|works gate)\b",
            re.I,
        ),
    ),
    ("testing_commissioning", re.compile(r"\b(commission\w*|site testing|testing at site|test and commission)\b", re.I)),
    ("installation", re.compile(r"\b(installation|install|erection)\b", re.I)),
    ("documentation", re.compile(r"\b(manuals?|documentation|as-?built|drawings? (will|shall))\b", re.I)),
    ("accessories", re.compile(r"\b(kits?|accessor\w+|termination|glands?|lugs)\b", re.I)),
    ("delivery", re.compile(r"\b(delivery|dispatch|shipment|ship the|lead time)\b", re.I)),
]

_EXCL = re.compile(
    r"(not included|\bexcluded?\b|\bexcl\b|\bextra\b|charged separately|charged at|will be charged|will be added|added at|billed|invoiced|"
    r"in addition|additional(ly)?\b(?! cost)|"
    r"at (an )?additional cost|in (the )?(buyer|client|customer|purchaser)'?s? (scope|account)|"
    r"(?<!witness )(?<!witnessed )(?<!witnessing )(?<!inspected )(?<!inspection )(?<!approved )(?<!approval )"
    r"(?<!attended )(?<!reviewed )(?<!verified )by (the )?(customer|client|buyer|purchaser|others)|"
    r"(customer|client|buyer|purchaser)'?s? (responsibility|account|scope)|not in (our|vendor'?s?) scope|outside (our|the) scope|"
    r"can be (offered|deputed|supplied|ordered)|may be ordered|on request|at actuals|on actuals|supervis\w+ only|"
    r"will be quoted separately|not in (our|the) (offer|price|quotation|quote)|not offered|optional|to be (arranged|provided|done) by|ex-?works|"
    r"does not cover|not (a )?part of|not covered|not quoted)",
    re.I,
)
_INCL = re.compile(
    r"(\bincluded\b|\binclusive\b|\bincludes\b|free of (charge|cost)|at no (extra |additional )?cost|\bin our scope\b|\bfor site\b|"
    r"\bfirm\b|\bfixed\b|part of (the |our |this )?(lump ?sum|price|supply|contract|offer)|bundled|within (our|the) (price|contract|scope)|"
    r"covered (within|by us|in)|is covered|supplied with|\bis provided\b|we will (install|test|commission)|our engineers will|"
    r"delivered at site|as part of|\bin (the |our )(quoted )?(price|amount|offer)\b|carriage paid|freight paid)",
    re.I,
)
# "at no extra cost", "free of charge" ... say the item IS included: removed before the exclusion test so the
# word "extra" / "additional" inside them is never read as an exclusion.
_FREE = re.compile(
    r"\b(at no|with no|without(?: any)?|no) (extra|additional|separate)(?: \w+){0,2} (cost|charges?|price)\b|"
    r"\bfree of (cost|charge)\b|\bwithout (any )?charges?\b",
    re.I,
)
_NOT_INCL = re.compile(r"\bnot (been )?included\b|\bnot inclusive\b", re.I)


@dataclass
class Clause:
    clause_type: str
    category: str
    amount: float | None


def classify_clause(text: str, spec_warranty_months: float | None = 60) -> Clause:
    category = "technical_statement"
    for cat, rx in _CATEGORY_RULES:
        if rx.search(text):
            category = cat
            break
    amts = money_amounts(text)
    amount = amts[0] if amts else None

    if category in ("boilerplate", "technical_statement"):
        return Clause(NEUTRAL, category, amount)
    if category in ("price_validity", "payment_terms", "delivery", "documentation", "technical_deviation"):
        if category == "documentation" and _EXCL.search(_FREE.sub(" ", text)) and amount is not None:
            return Clause(EXCLUSION, category, amount)
        return Clause(CONDITION, category, amount)
    if category == "price_escalation":
        if re.search(r"\b(firm|fixed|not subject to (escalation|variation))\b", text, re.I):
            return Clause(INCLUSION, category, amount)
        return Clause(CONDITION, category, amount)
    if category == "warranty":
        months = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*months?", text, re.I)]
        years = [float(n) * 12 for n in re.findall(r"(\d+(?:\.\d+)?)\s*years?", text, re.I)]
        nums = months + years
        if re.search(r"whichever is earlier", text, re.I) or (nums and spec_warranty_months and min(nums) < spec_warranty_months):
            return Clause(CONDITION, category, amount)
        return Clause(INCLUSION, category, amount)

    # scope-type categories: explicit exclusion beats inclusion
    unfree = _FREE.sub(" ", text)
    if _FREE.search(text) and not _NOT_INCL.search(text) and not _EXCL.search(unfree):
        return Clause(INCLUSION, category, amount)
    if _NOT_INCL.search(text) or (_EXCL.search(unfree) and not re.search(r"\binclusive of all\b", text, re.I)):
        return Clause(EXCLUSION, category, amount)
    if _INCL.search(text):
        return Clause(INCLUSION, category, amount)
    return Clause(NEUTRAL, category, amount)


# ---------------------------------------------------------------- adders (BR-20)
def adder_for(vendor_amount: float | None, peer_amounts: list[float]) -> tuple[float | None, str]:
    if vendor_amount is not None:
        return vendor_amount, "vendor_stated"
    peers = [p for p in peer_amounts if p is not None]
    if len(peers) >= 2:
        return float(statistics.median(peers)), "peer_median"
    return None, "unpriced"


# ---------------------------------------------------------------- anomalies (BR-24)
MIN_LOG_SCALE = 0.10  # ~10% ordinary vendor price dispersion; stops tiny peer MADs inflating z


def robust_z(log_values: np.ndarray, x: float, min_scale: float = MIN_LOG_SCALE) -> float:
    med = np.median(log_values)
    mad = np.median(np.abs(log_values - med))
    scale = max(1.4826 * mad, min_scale)
    return float((x - med) / scale)


def detect_line_anomalies(rows: list[dict[str, Any]], z_threshold: float = 3.5) -> dict[str, str]:
    """rows: dicts with line_id, vendor, scope_item, spec_quantity, quoted_quantity, unit_price.
    Returns {line_id: anomaly_type}. Peers = other vendors quoting the same scope item."""
    by_scope: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_scope.setdefault(r["scope_item"], []).append(r)
    flags: dict[str, str] = {}
    for grp in by_scope.values():
        for r in grp:
            if r["spec_quantity"] is not None and r["quoted_quantity"] != r["spec_quantity"]:
                flags[r["line_id"]] = "quantity_error"
                continue
            peers = [p for p in grp if p["vendor"] != r["vendor"] and p["unit_price"] > 0 and p["quoted_quantity"] == p["spec_quantity"]]
            if len(peers) < 3 or r["unit_price"] <= 0:
                continue
            logs = np.log([p["unit_price"] for p in peers])
            z = robust_z(logs, float(np.log(r["unit_price"])))
            if abs(z) > z_threshold:
                flags[r["line_id"]] = "too_low" if z < 0 else "too_high"
    return flags


# ---------------------------------------------------------------- ranking (BR-21, ADR-0007)
DAYS_PER_WEEK = 7
NO_DELIVERY = 10**9


def delivery_matters(gap_weeks: float, critical_path: bool = False, float_weeks: float | None = None) -> bool:
    """Delivery matters when the item is on the critical path or its float is below the delivery gap."""
    if critical_path:
        return True
    return float_weeks is not None and float_weeks < gap_weeks


def _price_key(v: dict[str, Any]) -> tuple[Any, ...]:
    return (v["leveled_total"], -(v["validity_days"] or 0), str(v["name"]))


# Vendor-stated delivery outside this range is kept and shown, but flagged and never used as a tie-break advantage.
MIN_DELIVERY_WEEKS, MAX_DELIVERY_WEEKS = 1, 104


def delivery_plausible(weeks: float) -> bool:
    return weeks is not None and MIN_DELIVERY_WEEKS <= float(weeks) <= MAX_DELIVERY_WEEKS


def _pick_in_band(band: list[dict[str, Any]], advantage_weeks: float, critical_path: bool, float_weeks: float | None) -> dict[str, Any]:
    """Lowest leveled price, unless another bid is faster by >= advantage_weeks AND delivery matters. An implausible
    (flagged) delivery counts as not stated: it neither wins the band nor stops price from winning."""
    cheapest = min(band, key=_price_key)
    if not delivery_plausible(cheapest["delivery_weeks"]):
        return cheapest
    faster = [
        v
        for v in band
        if v is not cheapest
        and delivery_plausible(v["delivery_weeks"])
        and cheapest["delivery_weeks"] - v["delivery_weeks"] >= advantage_weeks
        and delivery_matters(cheapest["delivery_weeks"] - v["delivery_weeks"], critical_path, float_weeks)
    ]
    return min(faster, key=lambda v: (v["delivery_weeks"], *_price_key(v))) if faster else cheapest


def rank_vendors(
    vendors: list[dict[str, Any]],
    tie_band_pct: float = 1.0,
    tie_delivery_advantage_weeks: float = 4,
    critical_path: bool = False,
    float_weeks: float | None = None,
) -> list[dict[str, Any]]:
    """vendors: {name, leveled_total, delivery_weeks, validity_days, eligible}. Eligible only, by leveled total
    (vendor-order invariant). Inside the tie band the LOWER price wins unless another bid is faster by at least
    `tie_delivery_advantage_weeks` and delivery matters (BR-21 as amended, ADR-0007)."""
    elig = sorted([v for v in vendors if v["eligible"] and v.get("leveled_total") is not None], key=_price_key)
    if not elig:
        return []
    best = elig[0]["leveled_total"]
    band = [v for v in elig if v["leveled_total"] <= best * (1 + tie_band_pct / 100)]
    pick = _pick_in_band(band, tie_delivery_advantage_weeks, critical_path, float_weeks)
    return [pick] + [v for v in elig if v is not pick]
