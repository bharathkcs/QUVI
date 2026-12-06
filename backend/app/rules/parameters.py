"""A4-03 parameter dictionary: canonical parameter names, aliases and unit dimensions (`parameters.yaml`).

Labels are matched on whole tokens (A4-04, via `app.trust.text`), and the longest alias found in a
label wins: "Rated impulse withstand voltage" is the impulse withstand, never the rated voltage.
"""
from __future__ import annotations
from typing import Any

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.rules.units import IncompatibleUnits, ureg
from app.rules.units import _unit as _pint_unit
from app.trust.text import normalise_text, token_pattern

_PATH = Path(__file__).with_name("parameters.yaml")

# unit dimension name -> a unit of that dimension (dimensionality is compared through pint)
_DIMENSION_UNIT = {"voltage": "V", "current": "A", "apparent_power": "VA", "power": "W", "length": "mm",
                   "temperature": "C", "time": "years", "mass": "kg", "sound": "dBA", "percentage": "%"}
_ALWAYS_EQUIVALENT = "rated"      # "Rated X" vs "X" is plain label variation on every datasheet
_FREQ = re.compile(r"^(k|m)?hz$", re.I)


@dataclass(frozen=True)
class Parameter:
    id: str
    name: str
    aliases: tuple[str, ...]
    dimension: tuple[str, ...]
    qualifier_equivalent: tuple[str, ...] = ()
    ambiguous_labels: tuple[str, ...] = ()     # labels that, word for word, may also mean this parameter


def label_key(text: str) -> str:
    """Normalised label: NFKC / homoglyphs / case via trust.text, hyphens, slashes and brackets to spaces."""
    t = normalise_text(text)
    t = re.sub(r"[-_/()\[\],;:.=]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


@lru_cache(maxsize=1)
def _raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(_PATH.read_text(encoding="utf-8"))
    return data


@lru_cache(maxsize=1)
def _qualifier_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((label_key(q), token_pattern(label_key(q))) for q in _raw().get("qualifiers", []))


def qualifier_words() -> tuple[str, ...]:
    """The qualifier phrases of parameters.yaml (`qualifiers:`), label-normalised."""
    return tuple(q for q, _ in _qualifier_patterns())


def label_qualifiers(label: str | None) -> frozenset[str]:
    """The qualifier words (see `qualifiers:` in parameters.yaml) that appear in `label`."""
    key = label_key(label or "")
    return frozenset(q for q, pat in _qualifier_patterns() if pat.search(key))


def qualifier_difference(spec_label: str | None, sub_label: str | None, param: Parameter) -> list[str]:
    """Qualifiers that appear in only one of the two labels and that the dictionary does not call equivalent."""
    diff = label_qualifiers(spec_label) ^ label_qualifiers(sub_label)
    return sorted(q for q in diff if q not in param.qualifier_equivalent)


@lru_cache(maxsize=1)
def parameters() -> tuple[Parameter, ...]:
    raw = _raw()["parameters"]
    out = []
    for pid, p in raw.items():
        aliases = tuple(dict.fromkeys(label_key(a) for a in [p["name"], *p.get("aliases", [])] if label_key(a)))
        explicit = {label_key(q) for q in p.get("qualifier_equivalent") or ()}
        from_aliases = set().union(*(label_qualifiers(a) for a in aliases))   # the dictionary's own aliases say so
        equivalent = explicit | from_aliases | {_ALWAYS_EQUIVALENT}
        ambiguous = tuple(label_key(a) for a in p.get("ambiguous_labels") or ())
        out.append(Parameter(pid, p["name"], aliases, tuple(p.get("dimension") or ()), tuple(sorted(equivalent)), ambiguous))
    return tuple(out)


def also_named(label: str | None, param: Parameter) -> Parameter | None:
    """Another dictionary parameter that `label`, word for word, may also name (see `ambiguous_labels`)."""
    key = label_key(label or "")
    return next((p for p in parameters() if p.id != param.id and key in p.ambiguous_labels), None)


@lru_cache(maxsize=1)
def _alias_patterns() -> tuple[tuple[re.Pattern[str], int, Parameter], ...]:
    pats = [(token_pattern(a), len(a.split()) * 1000 + len(a), p) for p in parameters() for a in p.aliases]
    return tuple(sorted(pats, key=lambda x: -x[1]))


def by_id(pid: str) -> Parameter | None:
    return next((p for p in parameters() if p.id == pid), None)


@lru_cache(maxsize=4096)
def resolve(label: str | None) -> Parameter | None:
    """The dictionary parameter named by `label` (longest whole-token alias wins), or None."""
    key = label_key(label or "")
    if not key:
        return None
    for pat, _, p in _alias_patterns():
        if pat.search(key):
            return p
    return None


def alias_prefix(text: str) -> tuple[str, str] | None:
    """If `text` starts with a known alias, split it into (label, rest). Used for lines with no ':'."""
    key = label_key(text)
    for pat, _, _p in _alias_patterns():
        m = pat.match(key)
        if m:
            return m.group(0), key[m.end():].strip()
    return None


def _dimensionality(unit: str | None) -> Any:
    if not unit:
        return None
    if _FREQ.match(unit.strip()):
        return "frequency"
    try:
        return ureg.Quantity(1, _pint_unit(unit)).dimensionality
    except IncompatibleUnits:
        return None


def dimension_agrees(a: str | None, b: str | None) -> bool | None:
    """True / False when both units are known; None when either is missing or unknown."""
    da, db = _dimensionality(a), _dimensionality(b)
    if da is None or db is None:
        return None
    return bool(da == db)


def unit_fits(param: Parameter, unit: str | None) -> bool | None:
    """Does `unit` belong to one of the parameter's dimensions? None when it cannot be told."""
    if not param.dimension or not unit:
        return None
    for dim in param.dimension:
        if dim == "frequency":
            if _dimensionality(unit) == "frequency":
                return True
            continue
        if dimension_agrees(_DIMENSION_UNIT[dim], unit):
            return True
    return False if _dimensionality(unit) is not None else None
