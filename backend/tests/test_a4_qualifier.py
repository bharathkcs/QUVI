"""A4-03 qualifier-aware parameter match (W3): a qualifier word changes what a number means."""
import pytest
from hypothesis import given, strategies as st

from app.agents.a4_submittal.datasheet import Candidate, match
from app.parsing.pdf import Line
from app.rules.parameters import by_id, qualifier_difference
from app.rules.submittal_rules import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, NOT_ASSESSED, overall


def _cand(label: str, value: str = "95 kV") -> Candidate:
    return Candidate(label, value, Line(page=1, n=1, text=f"{label}: {value}", bbox=(0, 0, 1, 1)))


def _kind(spec: str, sub: str, unit="kV", value="95 kV"):
    m = match(spec, [], unit, True, [_cand(sub, value)])
    return (m.kind, m.note) if m else None


@pytest.mark.parametrize("spec,sub,q", [
    ("Rated impulse withstand voltage", "Test impulse withstand voltage", "test"),
    ("Short time withstand current", "Peak short time withstand current", "peak"),
    ("Short time withstand current", "RMS short time withstand current", "rms"),
    ("Short time withstand current", "Continuous short time withstand current", "continuous"),
    ("Breaking current", "Minimum breaking current", "minimum"),
    ("Breaking current", "Maximum breaking current", "maximum"),
    ("Rated voltage", "Test voltage", "test"),
])
def test_qualifier_difference_goes_to_review(spec, sub, q):
    kind, note = _kind(spec, sub, unit="kV" if "voltage" in spec.lower() else "kA", value="95 kV" if "voltage" in spec.lower() else "95 kA")
    assert kind == "qualifier"
    assert note.startswith("label differs by qualifier:")
    assert note == f"label differs by qualifier: {q}"


def test_equivalent_qualifier_listed_in_dictionary_matches():
    assert _kind("Rated voltage", "Nominal voltage", value="11 kV")[0] == "dictionary"


def test_same_label_matches():
    assert _kind("Impulse withstand voltage", "Impulse withstand voltage")[0] == "dictionary"


def test_qualifier_difference_empty_when_dictionary_lists_equivalence():
    assert qualifier_difference("Rated current", "Nominal current", by_id("rated_current")) == []


def test_overall_not_approved_with_optional_gap():
    assert overall([COMPLIES, MISSING], [True, False]) == "APPROVED_AS_NOTED"
    assert overall([COMPLIES, DEVIATES], [True, False]) == "APPROVED_AS_NOTED"


@given(st.lists(st.sampled_from([COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, NOT_ASSESSED]), min_size=1, max_size=12),
       st.lists(st.booleans(), min_size=12, max_size=12))
def test_approved_never_coexists_with_non_complies(verdicts, mand):
    result = overall(verdicts, mand[:len(verdicts)])
    if result == "APPROVED":
        assert all(v == COMPLIES for v in verdicts)


@pytest.mark.parametrize("spec,sub,unit,value", [
    ("Short time withstand current", "Rated short time withstand current", "kA", "25 kA"),
    ("Impulse withstand voltage", "Rated lightning impulse withstand voltage", "kV", "95 kV"),
    ("Peak withstand current", "Dynamic withstand current", "kA", "63 kA"),
    ("Rated voltage", "Maximum system voltage", "kV", "12 kV"),
    ("Impedance", "Rated impedance", "%", "6 %"),
])
def test_alias_implied_qualifiers_are_equivalent(spec, sub, unit, value):
    assert _kind(spec, sub, unit=unit, value=value)[0] == "dictionary"


def test_qualifier_taken_from_alias_label_not_only_primary():
    m = match("Short time withstand current", ["rated short time withstand current"], "kA", True,
              [_cand("Rated short time withstand current", "25 kA")])
    assert m.kind == "dictionary"


def test_non_numeric_clause_unaffected_by_qualifier():
    m = match("Impulse withstand voltage", [], None, False, [_cand("Test impulse withstand voltage", "yes")])
    assert m and m.kind == "dictionary"


def test_overall_optional_missing_is_approved_as_noted_and_not_assessed_too():
    assert overall([COMPLIES, NOT_ASSESSED], [True, True]) == "APPROVED_AS_NOTED"
    assert overall([COMPLIES, NEEDS_REVIEW], [True, False]) == "APPROVED_AS_NOTED"
    assert overall([MISSING], [True]) == "REVISE_AND_RESUBMIT"
