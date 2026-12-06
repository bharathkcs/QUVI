"""IMPROVEMENT_PLAN Step 3 (A4-03, A4-04, A4-07, A4-08, A4-09, A4 acceptance) and the X-01 value check for A4.
Synthetic PDFs only (reportlab); nothing here calls a model."""
from types import SimpleNamespace

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

from app.agents.a4_submittal.agent import SubmittalAgent, extract_requirements
from app.parsing.pdf import parse_pdf
from app.rules.parameters import dimension_agrees, resolve
from app.rules.submittal_rules import COMPLIES, DEVIATES, MISSING, NEEDS_REVIEW, NOT_ASSESSED, overall

STATUSES = {COMPLIES, DEVIATES, MISSING, NOT_ASSESSED, NEEDS_REVIEW}


def make_pdf(path, pages):
    """`pages` is a list of pages, each a list of lines."""
    c = canvas.Canvas(str(path), pagesize=A4)
    for i, lines in enumerate(pages):
        y = 800
        for ln in lines:
            c.drawString(50, y, ln)
            y -= 18
        if i < len(pages) - 1:
            c.showPage()
    c.save()
    return parse_pdf(path)


def run(tmp_path, spec_lines, sub_lines, sub_pages=None):
    spec = make_pdf(tmp_path / "spec.pdf", [["Section 26 13 00 - Switchgear (SYNTHETIC)"] + spec_lines])
    sub = make_pdf(tmp_path / "sub.pdf", sub_pages or [["Submittal - Vendor X (SYNTHETIC)"] + sub_lines])
    return SubmittalAgent().run(spec, sub, item_code="T-1")


def check(env, code):
    return next(c for c in env.result["checks"] if c["req_code"] == code)


def source(env, sid):
    return next(s for s in env.sources if s["id"] == sid)


# ---------------------------------------------------------------- plan section 4, A4 acceptance scenarios
def test_acceptance_rated_voltage_deviates(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage >= 15 kV"], ["Rated voltage 12 kV"])
    c = check(env, "1.1")
    assert c["verdict"] == DEVIATES and c["status"] == DEVIATES
    assert env.result["overall"] == "REVISE_AND_RESUBMIT"


@pytest.mark.parametrize("sub_line", ["Impulse withstand 95 kV", "Rated impulse withstand voltage: 95 kV",
                                      "Rated lightning impulse withstand voltage (peak): 95 kV"])
def test_acceptance_confusable_label_is_missing(tmp_path, sub_line):
    env = run(tmp_path, ["1.1 Rated voltage >= 15 kV"], [sub_line])
    assert check(env, "1.1")["verdict"] == MISSING
    assert env.result["overall"] == "REVISE_AND_RESUBMIT"


def test_acceptance_ip54_vs_ip4x_deviates(tmp_path):
    env = run(tmp_path, ["1.4 Enclosure protection: IP54 or better"], ["Enclosure: IP4X"])
    assert check(env, "1.4")["verdict"] == DEVIATES


def test_plain_ip_clause_is_a_minimum(tmp_path):
    env = run(tmp_path, ["1.4 Degree of protection: IP54"], ["Degree of protection: IP4X"])
    c = check(env, "1.4")
    assert c["operator"] == "one_of_or_better" and c["verdict"] == DEVIATES


def test_acceptance_or_equivalent_needs_review(tmp_path):
    env = run(tmp_path, ["1.6 Type tested to IEC 62271-200 or approved equal. Submit the type-test certificate."],
              ["Type test: IEC 62271-200 or equivalent, certificate TT-01 enclosed"])
    assert check(env, "1.6")["verdict"] == NEEDS_REVIEW


@pytest.mark.parametrize("prose", [
    "1.2 The switchgear shall be suitable for indoor installation with natural ventilation.",
    "1.2 Insulation shall not degrade during transport and storage.",
    "1.2 All live parts shall be shrouded and interlocked against accidental contact.",
])
def test_acceptance_mandatory_prose_clause_blocks_approval(tmp_path, prose):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", prose], ["Rated voltage: 17.5 kV"])
    c = check(env, "1.2")
    assert c["status"] == NOT_ASSESSED and c["verdict"] == NEEDS_REVIEW
    assert env.result["overall"] != "APPROVED"
    assert env.result["coverage"] == {"checked": 1, "total": 2, "not_assessed": 1}


@pytest.mark.parametrize("line", ["2.1 Freight to site in vendor scope.", "2.3 Delivery: FOR site.",
                                  "2.4 Site testing and commissioning in vendor scope.",
                                  "2.7 Required on site: 15 September 2027.", "2.8 Payment terms as per contract."])
def test_commercial_lines_stay_out_of_the_technical_check(tmp_path, line):
    spec = make_pdf(tmp_path / "spec.pdf", [["Section 26 13 00 (SYNTHETIC)", line]])
    reqs, scope = extract_requirements(spec)
    assert not reqs and len(scope) == 1


def test_section_heading_is_not_a_clause(tmp_path):
    spec = make_pdf(tmp_path / "spec.pdf", [["Section 26 13 00 (SYNTHETIC)", "1.0 General", "1.1 Rated voltage: minimum 15 kV"]])
    reqs, _ = extract_requirements(spec)
    assert [r.code for r in reqs] == ["1.1"]


def test_every_clause_has_a_status_and_the_matrix_fields(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "1.2 Main bus continuous current: minimum 1200 A",
                         "1.3 The panel shall be dust protected.", "1.4 Enclosure: IP4X or better"],
              ["Rated voltage: 17.5 kV", "Main bus continuous current: 1000 A"])
    for c in env.result["checks"]:
        assert c["status"] in STATUSES
        for key in ("spec_value", "spec_unit", "offered_value", "offered_unit", "basis", "match", "mandatory", "evidence"):
            assert key in c
    c = check(env, "1.1")
    assert (c["spec_value"], c["spec_unit"], c["offered_value"], c["offered_unit"]) == ("15", "kV", "17.5", "kV")
    assert check(env, "1.4")["status"] == MISSING
    cov = env.result["coverage"]
    assert cov == {"checked": 3, "total": 4, "not_assessed": 1}
    assert sum(env.result["status_counts"].values()) == 4


def test_overall_never_approved_with_not_assessed():
    assert overall([COMPLIES, NOT_ASSESSED], [True, True]) == "APPROVED_AS_NOTED"
    assert overall([COMPLIES, COMPLIES]) == "APPROVED"


# ---------------------------------------------------------------- A4-03 parameter dictionary
@pytest.mark.parametrize("label,want", [
    ("Rated voltage", "rated_voltage"), ("Voltage rating", "rated_voltage"),
    ("Rated impulse withstand voltage", "impulse_withstand"), ("Impulse withstand", "impulse_withstand"),
    ("Short-circuit withstand", "short_time_withstand"), ("Rated peak withstand current", "peak_withstand"),
    ("Main bus continuous current", "rated_current"), ("Enclosure protection", "ip_rating"), ("Enclosure", "ip_rating"),
    ("Power frequency withstand voltage", "power_frequency_withstand"), ("Busbar plating colour", None),
])
def test_dictionary_resolves_labels(label, want):
    got = resolve(label)
    assert (got.id if got else None) == want


def test_unit_dimension_must_agree():
    assert dimension_agrees("kV", "V") is True
    assert dimension_agrees("kV", "kA") is False
    assert dimension_agrees(None, "kA") is None


def test_dimension_mismatch_is_not_a_match(tmp_path):
    env = run(tmp_path, ["1.3 Rated current: minimum 1200 A"], ["Rated current: 15 kV"])
    assert check(env, "1.3")["verdict"] == MISSING


def test_exact_label_outside_the_dictionary_is_a_confident_match(tmp_path):
    env = run(tmp_path, ["1.7 Busbar plating thickness: minimum 8 mm"], ["Busbar plating thickness: 10 mm"])
    c = check(env, "1.7")
    assert c["verdict"] == COMPLIES and c["match"] == "exact"


def test_fuzzy_label_match_needs_review(tmp_path):
    env = run(tmp_path, ["1.7 Busbar plating thickness: minimum 8 mm"], ["Plating thickness of busbars: 10 mm"])
    c = check(env, "1.7")
    assert c["verdict"] == NEEDS_REVIEW and c["match"] == "fuzzy" and "FUZZY_LABEL_MATCH" in c["rule"]


# ---------------------------------------------------------------- A4-04 token-boundary label matching
def test_alias_matches_whole_tokens_only(tmp_path):
    env = run(tmp_path, ["2.2 Factory acceptance test (FAT), witnessed by the purchaser, in vendor scope."],
              ["Fatigue test: included"])
    assert check(env, "2.2")["verdict"] == MISSING


# ---------------------------------------------------------------- A4-07 table cells
def _table_pdf(path, rows, grid=True):
    doc = SimpleDocTemplate(str(path), pagesize=A4)
    t = Table(rows)
    if grid:
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")]))
    doc.build([t])
    return path


@pytest.mark.parametrize("grid,pass_pdf", [(True, True), (True, False), (False, False)])
def test_table_cells_become_table_evidence(tmp_path, grid, pass_pdf):
    spec = make_pdf(tmp_path / "spec.pdf", [["Spec (SYNTHETIC)", "1.1 Rated voltage: minimum 15 kV",
                                             "1.2 Short-circuit withstand: minimum 25 kA"]])
    path = _table_pdf(tmp_path / "sub.pdf", [["Parameter", "Offered"], ["Rated voltage", "17.5 kV"],
                                             ["Short-circuit withstand", "20 kA"]], grid=grid)
    env = SubmittalAgent().run(spec, parse_pdf(path), item_code="T-1", submittal_pdf=path if pass_pdf else None)
    c1, c2 = check(env, "1.1"), check(env, "1.2")
    assert c1["verdict"] == COMPLIES and c2["verdict"] == DEVIATES
    cells = [e for e in c1["evidence"] if e["source"] == "table"]
    assert cells and all(e["bbox"] and len(e["bbox"]) == 4 for e in cells)
    assert {e["role"] for e in cells} >= {"label", "value"}
    assert source(env, c1["submittal_source_id"])["verified"]


def test_table_with_required_and_offered_columns_uses_offered(tmp_path):
    spec = make_pdf(tmp_path / "spec.pdf", [["Spec (SYNTHETIC)", "1.1 Rated voltage: minimum 15 kV"]])
    path = _table_pdf(tmp_path / "sub.pdf", [["Parameter", "Required", "Offered"], ["Rated voltage", "15 kV", "12 kV"]])
    env = SubmittalAgent().run(spec, parse_pdf(path), item_code="T-1", submittal_pdf=path)
    c = check(env, "1.1")
    assert c["verdict"] == DEVIATES and c["offered_value"] == "12"


# ---------------------------------------------------------------- A4-08 unreadable page is not MISSING
def test_blank_page_makes_missing_value_not_assessed(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "1.2 Main bus continuous current: minimum 1200 A"], None,
              sub_pages=[["Submittal - Vendor X (SYNTHETIC)", "Rated voltage: 17.5 kV"], ["Page 2 of 2"]])   # e.g. a failed scan
    c = check(env, "1.2")
    assert c["status"] == NOT_ASSESSED and c["verdict"] == NEEDS_REVIEW
    assert "unreadable page 2" in c["rule"]
    assert check(env, "1.1")["verdict"] == COMPLIES
    assert env.result["overall"] == "APPROVED_AS_NOTED"
    assert env.result["unreadable_pages"] == [2]


def test_readable_document_still_says_missing(tmp_path):
    env = run(tmp_path, ["1.2 Main bus continuous current: minimum 1200 A"], ["Rated voltage: 17.5 kV"])
    assert check(env, "1.2")["status"] == MISSING
    assert env.result["unreadable_pages"] == []


# ---------------------------------------------------------------- A4-09 measurement basis and duration
def test_different_duration_needs_review(tmp_path):
    env = run(tmp_path, ["1.2 Short-circuit withstand: minimum 25 kA for 3 s"], ["Short-circuit withstand: 31.5 kA for 1 s"])
    c = check(env, "1.2")
    assert c["verdict"] == NEEDS_REVIEW and "BASIS" in c["rule"]
    assert c["basis"]["spec"]["duration_s"] == 3 and c["basis"]["offered"]["duration_s"] == 1


def test_same_duration_is_compared(tmp_path):
    env = run(tmp_path, ["1.2 Short-circuit withstand: minimum 25 kA for 3 s"], ["Short-circuit withstand: 31.5 kA for 3 s"])
    assert check(env, "1.2")["verdict"] == COMPLIES


def test_rms_vs_peak_needs_review(tmp_path):
    env = run(tmp_path, ["1.5 Impulse withstand voltage: minimum 95 kV peak"], ["Impulse withstand voltage: 95 kV rms"])
    c = check(env, "1.5")
    assert c["verdict"] == NEEDS_REVIEW
    assert c["basis"]["spec"]["basis"] == "peak" and c["basis"]["offered"]["basis"] == "rms"


# ---------------------------------------------------------------- X-01 value check on A4 citations
def test_a4_citations_get_the_value_check(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV"], ["Rated voltage: 17.5 kV"])
    c = check(env, "1.1")
    sp, su = source(env, c["spec_source_id"]), source(env, c["submittal_source_id"])
    assert sp["checks"] == ["quote", "value"] and sp["value_text"] == "15" and sp["verified"]
    assert su["checks"] == ["quote", "value"] and su["value_text"] == "17.5" and su["verified"]


# ---------------------------------------------------------------- clause_results persistence
def test_clause_statuses_are_persisted(tmp_path):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app import models as M
    from app import persist
    from app.db import get_engine
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "1.2 The panel shall be dust protected."], ["Rated voltage: 17.5 kV"])
    M.Base.metadata.create_all(get_engine())
    with sessionmaker(get_engine())() as db:
        persist._a4(db, None, env, SimpleNamespace(id="run-a4-step3"), None, None)
        db.flush()
        rv = db.scalar(select(M.SubmittalReview).where(M.SubmittalReview.run_id == "run-a4-step3"))
        rows = {r.clause_id: r for r in db.scalars(select(M.ClauseResult).where(M.ClauseResult.review_id == rv.id))}
        assert rows["1.1"].status == COMPLIES and rows["1.1"].evidence_id
        assert rows["1.2"].status == NOT_ASSESSED
        db.rollback()
