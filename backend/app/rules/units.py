"""Unit-aware comparison (spec 9 / A4, BR-32). Verdicts come from this
module, never from an LLM."""
from __future__ import annotations

import math
from dataclasses import dataclass

import pint

ureg = pint.UnitRegistry()
# Quantities pint would otherwise treat as compatible (VA vs W) or lacks.
ureg.define("vamp = [apparent_power] = VA_")
ureg.define("dba_level = [sound_level] = dBA_")
ureg.define("pct_unit = [percentage] = pct_")

# Spec-document spellings -> pint unit names.
_ALIASES = {
    "kv": "kilovolt", "v": "volt", "ka": "kiloampere", "a": "ampere",
    "kva": "kilovamp", "mva": "megavamp", "va": "vamp",
    "kw": "kilowatt", "mw": "megawatt", "w": "watt",
    "mm": "millimeter", "m": "meter", "in": "inch", "inch": "inch", "inches": "inch",
    "year": "year", "years": "year", "yr": "year", "yrs": "year",
    "month": "month", "months": "month", "week": "week", "weeks": "week", "day": "day", "days": "day",
    "c": "degC", "°c": "degC", "degc": "degC", "f": "degF", "°f": "degF", "degf": "degF",
    "kg": "kilogram", "t": "metric_ton", "tonne": "metric_ton", "tonnes": "metric_ton",
    "dba": "dba_level", "db(a)": "dba_level", "%": "pct_unit", "pct": "pct_unit",
    "k": "kelvin", "kwh": "kilowatt_hour", "min": "minute", "mins": "minute", "minute": "minute", "minutes": "minute",
    "h": "hour", "hr": "hour", "hrs": "hour", "hour": "hour", "hours": "hour", "s": "second", "hz": "hertz", "khz": "kilohertz",
    "m3/h": "meter**3/hour", "m3/s": "meter**3/second", "l/min": "liter/minute", "l/s": "liter/second",
    "mm2": "millimeter**2", "cm2": "centimeter**2", "m2": "meter**2", "bar": "bar", "kpa": "kilopascal", "mpa": "megapascal",
    "pa": "pascal", "psi": "psi", "cm": "centimeter", "km": "kilometer", "hp": "horsepower", "tr": "refrigeration_ton",
}
# Prefix case changes the quantity (mA is milli, MA is mega): these spellings count only as written.
_CASE_SENSITIVE = {"mA": "milliampere", "mV": "millivolt"}
_BASE_LABEL = {"volt": "V", "ampere": "A", "vamp": "VA", "watt": "W", "meter": "m", "second": "s",
               "kilogram": "kg", "kelvin": "K", "dba_level": "dBA", "pct_unit": "%"}


class IncompatibleUnits(Exception):
    pass


@dataclass
class Comparison:
    spec_base: float    # both values in base units: used for the decision
    sub_base: float
    label: str          # base unit label
    spec_disp: float = 0.0   # both values in the SPEC's unit: used for the rule text
    sub_disp: float = 0.0
    disp_unit: str = ""


def _unit(u: str | None) -> str:
    raw = (u or "").strip()
    if raw in _CASE_SENSITIVE:
        return _CASE_SENSITIVE[raw]
    key = raw.lower().replace("³", "3").replace("²", "2")
    if key in ("ma", "mv") or key not in _ALIASES:
        raise IncompatibleUnits(f"unknown unit '{u}'")
    return _ALIASES[key]


def to_base(value: float, unit: str | None) -> tuple[float, str]:
    """Convert to the SI-like base unit of the quantity's dimension."""
    q = ureg.Quantity(float(value), _unit(unit))
    if q.units == ureg.degC or q.units == ureg.degF:
        return float(q.to("degC").magnitude), "°C"
    base = q.to_base_units()
    name = str(list(base.units._units.keys())[0]) if len(base.units._units) == 1 else str(base.units)
    return float(base.magnitude), _BASE_LABEL.get(name, name)


WATER_PA_PER_M = 9806.65        # pump head: one metre of fresh water column (1000 kg/m3 at g = 9.80665)


def _head_pressure_swap(spec_value: float, spec_unit: str | None, sub_value: float, sub_unit: str | None) -> tuple[float, float, str, str] | None:
    """A pump head in metres can be offered as a pressure in bar and the other way round: express the pressure as a column of
    water, so 9.35 bar compares as 95.4 m. The datasheet matcher only pairs the two when the labels say head."""
    try:
        sd, ud = ureg.Quantity(1, _unit(spec_unit)).dimensionality, ureg.Quantity(1, _unit(sub_unit)).dimensionality
    except IncompatibleUnits:
        return None
    length, pressure = ureg.Quantity(1, "meter").dimensionality, ureg.Quantity(1, "pascal").dimensionality
    if sd == length and ud == pressure:
        return spec_value, float(ureg.Quantity(sub_value, _unit(sub_unit)).to("pascal").magnitude) / WATER_PA_PER_M, "m", "m"
    if sd == pressure and ud == length:
        return float(ureg.Quantity(spec_value, _unit(spec_unit)).to("pascal").magnitude) / WATER_PA_PER_M, sub_value, "m", "m"
    return None


def compare(spec_value: float, spec_unit: str | None, sub_value: float, sub_unit: str | None) -> Comparison:
    swapped = _head_pressure_swap(spec_value, spec_unit, sub_value, sub_unit)
    if swapped is not None:
        spec_value, sub_value, spec_unit, sub_unit = swapped
    sq = ureg.Quantity(1, _unit(spec_unit))
    uq = ureg.Quantity(1, _unit(sub_unit))
    if sq.dimensionality != uq.dimensionality:
        raise IncompatibleUnits(f"'{spec_unit}' vs '{sub_unit}'")
    s, label = to_base(spec_value, spec_unit)
    u, _ = to_base(sub_value, sub_unit)
    disp = float(ureg.Quantity(float(sub_value), _unit(sub_unit)).to(_unit(spec_unit)).magnitude)
    return Comparison(s, u, label, float(spec_value), disp, (spec_unit or "").strip())


def isclose(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def fmt(x: float) -> str:
    return f"{x:.10g}"
