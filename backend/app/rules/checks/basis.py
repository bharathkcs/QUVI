"""Measurement basis and duration (A4-09): rms vs peak, 1 s vs 3 s. Values on a different basis are not
compared; the clause goes to an engineer (BASIS_MISMATCH)."""
from __future__ import annotations
from typing import Any

import re

from app.rules.checks import CheckInput, register
from app.rules.units import fmt
from app.rules.verdict import NEEDS_REVIEW, Verdict

_BASIS = re.compile(r"(?<![a-z])(r\.?m\.?s\.?|peak|crest)(?![a-z])", re.I)
_DURATION = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(s|sec|secs|seconds?|min|mins|minutes?)(?![a-z])", re.I)


def parse_basis(text: str | None) -> dict[str, Any]:
    """{'basis': 'rms' | 'peak' | None, 'duration_s': float | None} read from a clause or an offered value."""
    t = text or ""
    b = _BASIS.search(t)
    basis = None
    if b:
        basis = "peak" if b.group(1).lower() in ("peak", "crest") else "rms"
    d = _DURATION.search(t)
    dur = None
    if d:
        dur = float(d.group(1)) * (60.0 if d.group(2).lower().startswith("m") else 1.0)
        dur = int(dur) if dur.is_integer() else dur
    return {"basis": basis, "duration_s": dur}


_TIME_UNIT = re.compile(r"^(s|sec|secs|seconds?|min|mins|minutes?|h|hrs?|hours?)$", re.I)


@register("basis")
def basis(inp: CheckInput) -> Verdict | None:
    spec, sub = parse_basis(inp.spec_text), parse_basis(inp.sub_text)
    if spec["basis"] and sub["basis"] and spec["basis"] != sub["basis"]:
        return Verdict(NEEDS_REVIEW, f"BASIS_MISMATCH: spec is {spec['basis']}, offered value is {sub['basis']}; not compared")
    # When the clause itself is a time ("battery autonomy >= 15 min"), the duration read is the compared value,
    # not a measurement basis; the numeric check already compares it.
    if spec["duration_s"] is not None and not _TIME_UNIT.match((inp.spec_unit or "").strip()):
        if sub["duration_s"] is None:
            return Verdict(NEEDS_REVIEW, f"BASIS_MISMATCH: spec asks for {fmt(spec['duration_s'])} s, offered value states no duration")
        if spec["duration_s"] != sub["duration_s"]:
            return Verdict(NEEDS_REVIEW, f"BASIS_MISMATCH: spec asks for {fmt(spec['duration_s'])} s, offered value is for "
                                         f"{fmt(sub['duration_s'])} s; not compared")
    return None
