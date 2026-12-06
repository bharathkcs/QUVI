"""Workstream A fixes for Submittal check: a clause that names a standard or a witnessed test is never approved on a
label match; OCR-typical spellings (KA, a dropped hyphen, head in bar) and datasheet rounding do not cause false alarms."""
import pytest

from app.agents.a4_submittal.evidence import base_standard, edition_year, standard_found, witness_found
from tests.test_a4_step3 import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, check, make_pdf, run


def _doc(tmp_path, lines):
    return make_pdf(tmp_path / "d.pdf", [lines])


@pytest.mark.parametrize("lines, want", [
    (["Type tested to IEC 60502-2; certificate SYN-1 enclosed"], COMPLIES),
    (["Type tested to IEC 60502-2:1997; certificate SYN-1 enclosed"], DEVIATES),            # superseded edition
    (["Type tested to IEC 60840; certificate SYN-1 enclosed"], DEVIATES),                    # a different standard
    (["All cables conform to applicable international standards"], MISSING),                  # blanket claim
    (["Type test certificate to follow after order, IEC 60502-2"], MISSING),
    (["Warranty: 24 months"], MISSING),                                                      # silence
])
def test_standard_clause_needs_a_positive_statement(tmp_path, lines, want):
    got = standard_found("IEC 60502-2", False, _doc(tmp_path, lines))
    assert got.verdict.verdict == want


def test_standard_with_or_equivalent_is_not_a_pass(tmp_path):
    got = standard_found("IEC 62271-200", True, _doc(tmp_path, ["Type test: IEC 62271-200 or equivalent, certificate TT-01"]))
    assert got.verdict.verdict == NEEDS_REVIEW


@pytest.mark.parametrize("line, want", [
    ("Test witnessing: Customer inspector may attend all tests", COMPLIES),
    ("Witnessing of the tests is accepted", COMPLIES),
    ("No witness offered; internal quality department tests only", DEVIATES),
    ("Inspection by the purchaser is not permitted", DEVIATES),
])
def test_witness_clause(tmp_path, line, want):
    assert witness_found(_doc(tmp_path, [line])).verdict.verdict == want


def test_witness_silence_is_missing(tmp_path):
    assert witness_found(_doc(tmp_path, ["Colour: RAL 7035"])).verdict.verdict == MISSING


def test_standard_helpers():
    assert base_standard("IEC 60502-2:1997") == "IEC60502-2"
    assert edition_year("IEC 60502-2:1997") == 1997 and edition_year("no standard here") is None


def test_agent_never_approves_a_silent_standard_clause(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "1.2 Type tested to IEC 62271-200. Submit the type-test certificate."],
              ["Rated voltage: 17.5 kV"])
    assert check(env, "1.2")["verdict"] != COMPLIES and env.result["overall"] != "APPROVED"


def test_kA_written_in_capitals_is_the_same_unit(tmp_path):
    env = run(tmp_path, ["1.1 Short-circuit rating (1 s): minimum 31.5 kA"], ["Short-circuit rating (1 s): 35.86 KA"])
    assert check(env, "1.1")["verdict"] == COMPLIES


def test_dropped_hyphen_in_a_label_still_matches_exactly(tmp_path):
    env = run(tmp_path, ["1.1 Conductor cross-section: minimum 400 mm2"], ["Conductor crosssection: 502.54 mm2"])
    c = check(env, "1.1")
    assert c["verdict"] == COMPLIES and c["match"] != "fuzzy"


def test_head_offered_in_bar_is_compared_as_a_water_column(tmp_path):
    env = run(tmp_path, ["1.1 Rated head: not less than 90 m."], ["Rated head: 9.3548 bar"])
    assert check(env, "1.1")["verdict"] == COMPLIES
    env = run(tmp_path, ["1.1 Rated head: not less than 90 m."], ["Rated head: 8.5 bar"])
    assert check(env, "1.1")["verdict"] == DEVIATES
