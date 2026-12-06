"""Commercial normalisation rules for A3 (IMPROVEMENT_PLAN A3-04, A3-05, A3-06, ladder step 3).

- `detect_tax_basis`  incl. / excl. GST on a line, with the rate when printed (A3-05).
- `parse_boq_line`    "Item 1: VCB panel, 8 nos @ INR 25,00,000 = INR 2,00,00,000" -> qty, unit, rate, amount.
- `qty_check`         vendor qty/unit vs RFQ qty/unit, unit conversion with pint (A3-06).
- `load_fx_table`     dated FX table from config/fx_rates.yaml, only when it is enabled for bids (A3-04).
- `load_allowances`   dated allowances from config/allowances.yaml, verified rows only (ladder step 3).

Deterministic; nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

import re
from dataclasses import dataclass

from app.rules.units import IncompatibleUnits, ureg

DEFAULT_GST_RATE = 0.18
TOTAL_TOLERANCE = 0.005          # printed total vs sum of its parts (A3-02: +/- 0.5%)
ARITHMETIC_TOLERANCE = 0.005     # qty x rate vs amount (A3-07)

# ---------------------------------------------------------------- tax basis (A3-05)
_TAX = r"(?:gst|igst|cgst|sgst|vat|taxes|tax|duties)"
_RATE = re.compile(r"(?:gst|tax)\D{0,12}?(\d{1,2}(?:\.\d+)?)\s*%|(\d{1,2}(?:\.\d+)?)\s*%\s*(?:gst|tax)", re.I)
_INCL_TAX = re.compile(
    rf"\b(?:inclusive of (?:all )?{_TAX}|incl\.?(?: of)? (?:all )?{_TAX}|including (?:all )?{_TAX}|{_TAX} (?:is |are )?(?:included|inclusive)|"
    rf"with {_TAX}|all[- ]inclusive of {_TAX}|{_TAX}\b[^.:;]{{0,30}}?\b(?:included|inclusive|incl)\b)", re.I)
_EXCL_TAX = re.compile(
    rf"(?:\+\s*{_TAX}\b|\bplus {_TAX}\b|\bexclusive of (?:all )?{_TAX}\b|\bexcl\.?(?: of)? (?:all )?{_TAX}\b|\bexcluding (?:all )?{_TAX}\b|"
    rf"\b{_TAX}\b[^.]{{0,40}}\b(?:extra|additional|charged separately|will be (?:charged|added|levied|payable)|as applicable)\b|"
    rf"\b{_TAX} (?:is |are )?not included\b|\bbefore (?:all )?{_TAX}\b|\bex[- ]{_TAX}\b|\bnet of (?:all )?{_TAX}\b|"
    rf"\b{_TAX} (?:is |are )?excluded\b)", re.I)


def detect_tax_basis(text: str) -> tuple[str | None, float | None]:
    """('incl_gst' | 'excl_gst' | None, rate as a fraction or None). 'GSTIN' never counts."""
    t = re.sub(r"\bgstin\b\S*", " ", text, flags=re.I)
    basis = "excl_gst" if _EXCL_TAX.search(t) else "incl_gst" if _INCL_TAX.search(t) else None
    if basis is None:
        return None, None
    m = _RATE.search(t)
    rate = float(m.group(1) or m.group(2)) / 100 if m else None
    return basis, rate


# ---------------------------------------------------------------- BOQ line items (A3-06, A3-07)
_COUNT_UNITS = {"no": "nos", "no.": "nos", "nos": "nos", "nos.": "nos", "nr": "nos", "number": "nos", "numbers": "nos",
                "ea": "nos", "each": "nos", "pc": "nos", "pcs": "nos", "piece": "nos", "pieces": "nos", "unit": "nos", "units": "nos",
                "set": "set", "sets": "set", "lot": "lot", "lots": "lot", "ls": "lot", "job": "lot"}
_PINT_UNITS = {"m": "meter", "rm": "meter", "rmt": "meter", "mtr": "meter", "mtrs": "meter", "metre": "meter", "metres": "meter",
               "meter": "meter", "meters": "meter", "km": "kilometer", "kg": "kilogram", "t": "metric_ton", "mt": "metric_ton",
               "tonne": "metric_ton", "tonnes": "metric_ton"}
_UNIT_WORDS = sorted(set(_COUNT_UNITS) | set(_PINT_UNITS), key=len, reverse=True)
_UNIT_RX = "|".join(re.escape(u) for u in _UNIT_WORDS)
_CUR = r"(?:INR|Rs\.?|₹)"
_NUM = r"\d[\d,]*(?:\.\d+)?"
_BOQ = re.compile(
    rf"^\s*(?:item\s*(?:no\.?\s*)?(?P<no>\d+)\s*[:.)-]\s*)?(?P<desc>.+?)[,:]?\s+(?:qty\.?\s*)?(?P<qty>{_NUM})\s*(?P<unit>{_UNIT_RX})(?![a-z])\s*"
    rf"(?:x|@|×|at)\s*{_CUR}\s*(?P<rate>{_NUM})\s*(?:per\s+\w+\s*)?(?:=|:|amount)?\s*{_CUR}\s*(?P<amount>{_NUM})\s*\.?\s*$", re.I)
_RFQ_ITEM = re.compile(rf"^\s*item\s*(?:no\.?\s*)?(?P<no>\d+)\s*[:.)-]\s*(?P<desc>.+?)[,:]?\s+(?:qty\.?\s*)?(?P<qty>{_NUM})\s*"
                       rf"(?P<unit>{_UNIT_RX})\.?\s*$", re.I)


@dataclass(frozen=True)
class BoqLine:
    item_no: int | None
    description: str
    qty: float
    unit: str
    rate: float
    amount: float


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_boq_line(text: str) -> BoqLine | None:
    m = _BOQ.match(text)
    if not m:
        return None
    return BoqLine(int(m.group("no")) if m.group("no") else None, m.group("desc").strip(" ,:-"), _num(m.group("qty")),
                   m.group("unit").lower(), _num(m.group("rate")), _num(m.group("amount")))


def parse_rfq_item(text: str) -> dict[str, Any] | None:
    """An RFQ BOQ line without prices: 'Item 1: VCB panel, 10 nos'."""
    m = _RFQ_ITEM.match(text)
    if not m:
        return None
    return {"item_no": int(m.group("no")), "item": m.group("desc").strip(" ,:-"), "qty": _num(m.group("qty")), "unit": m.group("unit").lower()}


def arithmetic_ok(line: BoqLine) -> bool:
    expect = line.qty * line.rate
    return abs(expect - line.amount) <= max(abs(line.amount), 1.0) * ARITHMETIC_TOLERANCE


def _canon(unit: str) -> tuple[str, str]:
    u = (unit or "").strip().lower()
    if u in _COUNT_UNITS:
        return "count", _COUNT_UNITS[u]
    if u in _PINT_UNITS:
        return "pint", _PINT_UNITS[u]
    raise IncompatibleUnits(f"unknown unit '{unit}'")


def qty_check(vendor_qty: float, vendor_unit: str, rfq_qty: float, rfq_unit: str) -> tuple[str, float | None]:
    """('ok' | 'mismatch' | 'not_convertible', vendor qty expressed in the vendor's unit that the RFQ asks for).
    For 'mismatch' the second value is the RFQ quantity in the vendor's unit, so `rate x that` prices the RFQ."""
    try:
        vk, vu = _canon(vendor_unit)
        rk, ru = _canon(rfq_unit)
    except IncompatibleUnits:
        return "not_convertible", None
    if vk != rk or (vk == "count" and vu != ru):
        return "not_convertible", None
    if vk == "count":
        rfq_in_vendor = float(rfq_qty)
    else:
        q = ureg.Quantity(float(rfq_qty), ru)
        if q.dimensionality != ureg.Quantity(1, vu).dimensionality:
            return "not_convertible", None
        rfq_in_vendor = float(q.to(vu).magnitude)
    if abs(rfq_in_vendor - vendor_qty) <= max(abs(rfq_in_vendor), 1e-9) * 1e-6:
        return "ok", float(vendor_qty)
    return "mismatch", rfq_in_vendor


def total_mismatch(total: float, parts: list[float]) -> bool:
    """A printed total that disagrees with the sum of its printed parts by more than 0.5% (A3-02)."""
    return bool(parts) and abs(sum(parts) - total) > abs(total) * TOTAL_TOLERANCE


# ---------------------------------------------------------------- config tables (A3-04, ladder step 3)
def load_fx_table() -> dict[str, dict[str, Any]]:
    """{currency: {rate, as_of, source}} from config/fx_rates.yaml, or {} when the table is not enabled for bids."""
    from app.config import load_yaml
    y = load_yaml("fx_rates.yaml") or {}
    if not y.get("apply_to_bids"):
        return {}
    return {k.upper(): {"rate": float(v["rate"]), "as_of": str(v.get("as_of") or y.get("as_of")), "source": v.get("source")}
            for k, v in (y.get("rates") or {}).items()}


def load_allowances(category: str) -> dict[str, dict[str, Any]]:
    """{scope code: {amount, low, high, as_of, verified, source}} for the category (all rows; callers plug verified ones only)."""
    from app.config import load_yaml
    y = load_yaml("allowances.yaml") or {}
    return {k: dict(v) for k, v in ((y.get("categories") or {}).get(category) or {}).items()}
