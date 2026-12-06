"""A4 label matching after W3: the spec's own label, bilingual labels, swapped qualifiers, values split from their
label, standards written with a full stop / Unicode hyphen, time-valued clauses. Synthetic data only."""
import pytest

from app.agents.a4_submittal.agent import Requirement, _decide_value, parse_value
from app.agents.a4_submittal.datasheet import Candidate, _header_columns, match, matching_label
from app.parsing.pdf import Line
from app.rules.checks import CheckInput, run_check
from app.rules.submittal_rules import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, is_not_provided, overall
from tests.test_a4_step3 import check, run


def _cand(label: str, value: str) -> Candidate:
    return Candidate(label, value, Line(page=1, n=1, text=f"{label}: {value}", bbox=(0, 0, 1, 1)))


def _match(spec: str, unit: str, *cands: tuple[str, str]):
    return match(spec, [], unit, True, [_cand(lab, val) for lab, val in cands])


# ---------------------------------------------------------------- a numeric match across a differing qualifier
def test_rated_impulse_wording_is_reviewed_never_complies(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: at least 24 kV", "1.2 Impulse withstand voltage: at least 95 kV"],
              ["Rated voltage: 26 kV", "Rated impulse withstand voltage: 95 kV"])
    c = check(env, "1.2")
    assert c["status"] == NEEDS_REVIEW and c["status"] != COMPLIES
    assert "label differs by qualifier: rated" in c["rule"]
    assert env.result["overall"] != "APPROVED"


def test_lightning_impulse_wording_still_matches():
    assert _match("Impulse withstand voltage", "kV", ("Rated lightning impulse withstand voltage", "95 kV")).kind == "dictionary"


@pytest.mark.parametrize("spec,sub", [
    ("Rated power (ONAN)", "Rated power (ONAF)"),
    ("Winding temperature rise", "Top-oil temperature rise"),
])
def test_swapped_condition_is_a_qualifier_difference(spec, sub):
    m = _match(spec, "kVA" if "power" in spec else "K", (sub, "100 kVA" if "power" in spec else "50 K"))
    assert m.kind == "qualifier" and m.note.startswith("label differs by qualifier:")


def test_typical_value_is_a_qualifier_difference():
    m = _match("No-load loss", "W", ("Typical no-load loss", "2755 W"))
    assert m.kind == "qualifier" and "typical" in m.note


def test_peak_offered_for_short_time_is_reviewed_not_missing():
    m = _match("Rated short-time withstand current (3 s)", "kA", ("Peak withstand current", "100 kA"))
    assert m is not None and m.kind == "qualifier"


def test_rated_current_is_not_offered_for_short_time_withstand():
    assert _match("Rated short-time withstand current", "kA", ("Rated current", "1400 A")) is None


# ---------------------------------------------------------------- benign label variation
def test_spec_label_word_for_word_is_a_match():
    m = _match("Acoustic noise at 1 m", "dB(A)", ("Acoustic noise at 1 m", "72 dB(A)"))
    assert m.kind in ("dictionary", "exact")


def test_bilingual_label_matches_on_its_latin_part():
    assert matching_label("மதிப்பு (ONAN) / Rated power (ONAN)") == "Rated power (ONAN)"
    assert matching_label("HV / LV ratio") == "HV / LV ratio"
    m = _match("Rated power", "kVA", ("रेटेड क्षमता / Rated power", "2 MVA"))
    assert m.kind == "dictionary"


def test_value_beside_label_beats_label_split_from_its_value():
    m = _match("Rated normal current of main busbar", "A",
               ("Rated normal current", "of main busbar"), ("Rated normal current of main busbar", "1250 A"))
    assert m.candidate.value == "1250 A"


def test_explicit_tbd_beats_label_split_from_its_value():
    m = _match("Rated normal current of main busbar", "A",
               ("Rated normal current", "of main busbar"), ("Rated normal current of main busbar", "- TBD"))
    assert is_not_provided(m.candidate.value)


def test_data_row_with_bare_number_is_not_a_header():
    assert _header_columns(["Ambient temperature rating", "°C", "35.2"]) is None
    assert _header_columns(["Parameter", "Unit", "Guaranteed value"]) == (0, 2, 1)


def test_unit_column_before_value_is_read():
    req = Requirement("1.1", "Lightning impulse withstand voltage", "min", "95", "kV", True,
                      Line(page=1, n=1, text="1.1 Lightning impulse withstand voltage: minimum 95 kV", bbox=(0, 0, 1, 1)))
    assert parse_value(req, "kV 103.8") == ("103.8", "kV")


# ---------------------------------------------------------------- standards, time values, not-provided
@pytest.mark.parametrize("offered", ["IEC 62040-3", "IEC 62040‐3", "iec 62040-3,"])
def test_same_standard_with_full_stop_or_unicode_hyphen_complies(offered):
    assert run_check("standard", CheckInput("IEC 62040-3.", None, offered, None)).verdict == COMPLIES


def test_withdrawn_standard_needs_review_with_replacement_note():
    # BR-33: a different standard is NEEDS_REVIEW, never auto-decided; a withdrawn one says what replaced it
    v = run_check("standard", CheckInput("IEC 62271-200", None, "IEC 60298", None))
    assert v.verdict == NEEDS_REVIEW and "withdrawn, replaced by IEC 62271-200" in v.rule


def test_withdrawn_standard_list_comes_from_config():
    from app.rules.checks.standard import withdrawn_standards
    table = withdrawn_standards()
    assert table["IEC 60298"] == "IEC 62271-200" and table["IEC 60146-4"] == "IEC 62040-3"


def test_withdrawn_lookup_tolerates_unicode_dash_and_full_stop():
    v = run_check("standard", CheckInput("IEC 62271-103", None, "IEC 60265‑1.", None))
    assert v.verdict == NEEDS_REVIEW and "replaced by IEC 62271-103" in v.rule


def test_time_valued_clause_is_compared_not_basis_mismatch():
    req = Requirement("1.3", "Battery autonomy at full load", "min", "15", "min", True,
                      Line(page=1, n=1, text="1.3 Battery autonomy at full load: minimum 15 min", bbox=(0, 0, 1, 1)))
    assert _decide_value(req, "Battery autonomy at full load", "18.6 min").verdict == COMPLIES
    assert _decide_value(req, "Battery autonomy at full load", "12 min").verdict == DEVIATES


def test_duration_basis_still_checked_for_non_time_values():
    v = run_check("basis", CheckInput(spec_unit="kA", spec_text="minimum 25 kA for 3 s", sub_text="31.5 kA for 1 s"))
    assert v is not None and "BASIS_MISMATCH" in v.rule


def test_to_follow_with_no_break_space_is_not_provided():
    assert is_not_provided("IEC 62271-200 - certificate to follow")


def test_verdict_policy_approved_only_when_every_clause_complies():
    assert overall([COMPLIES, COMPLIES]) == "APPROVED"
    assert overall([COMPLIES, NEEDS_REVIEW]) == "APPROVED_AS_NOTED"
    assert overall([COMPLIES, DEVIATES], [True, False]) == "APPROVED_AS_NOTED"      # optional ("preferably") deviation
    assert overall([COMPLIES, MISSING], [True, True]) == "REVISE_AND_RESUBMIT"


def test_overall_optional_gaps_never_resubmit_and_never_approve():
    # BR-30: only MANDATORY DEVIATES/MISSING resubmit; W3: APPROVED only when every clause COMPLIES
    assert overall([COMPLIES, MISSING], [True, False]) == "APPROVED_AS_NOTED"
    assert overall([COMPLIES, NEEDS_REVIEW], [True, False]) == "APPROVED_AS_NOTED"
    assert overall([DEVIATES, COMPLIES], [True, False]) == "REVISE_AND_RESUBMIT"
