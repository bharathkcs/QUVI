"""A4-10 check: measurement basis and duration (A4-09)."""
import pytest

from app.rules.checks import CheckInput, run_check
from app.rules.checks.basis import parse_basis
from app.rules.verdict import NEEDS_REVIEW


@pytest.mark.parametrize("text,basis,dur", [
    ("25 kA for 3 s", None, 3), ("31.5 kA (1 sec)", None, 1), ("95 kV peak", "peak", None), ("28 kV r.m.s., 1 min", "rms", 60),
    ("95 kV crest", "peak", None), ("40 ms opening time", None, None), ("1.2 Short-circuit withstand", None, None),
])
def test_parse_basis(text, basis, dur):
    assert parse_basis(text) == {"basis": basis, "duration_s": dur}


@pytest.mark.parametrize("spec,sub,flag", [
    ("minimum 25 kA for 3 s", "31.5 kA for 1 s", True), ("minimum 25 kA for 3 s", "31.5 kA for 3 s", False),
    ("minimum 25 kA for 3 s", "31.5 kA", True), ("minimum 95 kV peak", "95 kV rms", True),
    ("minimum 95 kV peak", "95 kV", False), ("minimum 15 kV", "17.5 kV", False),
])
def test_basis_check(spec, sub, flag):
    v = run_check("basis", CheckInput(spec_text=spec, sub_text=sub))
    assert (v is not None and v.verdict == NEEDS_REVIEW and "BASIS_MISMATCH" in v.rule) is flag
