"""IMPROVEMENT_PLAN A4-01, A4-02, A4-05, A4-06: no silent approvals, comparator grammar, IP digits, "or equivalent".
Synthetic one-page PDFs only."""
import re

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.agents.a4_submittal.agent import _MINMAX, SubmittalAgent
from app.parsing.pdf import parse_pdf
from app.rules.submittal_rules import COMPLIES, DEVIATES, NEEDS_REVIEW, decide


def make_pdf(path, lines):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return parse_pdf(path)


def run(tmp_path, spec_lines, sub_lines):
    spec = make_pdf(tmp_path / "spec.pdf", ["Section 26 13 00 - Switchgear (SYNTHETIC)"] + spec_lines)
    sub = make_pdf(tmp_path / "sub.pdf", ["Submittal - Vendor X (SYNTHETIC)"] + sub_lines)
    return SubmittalAgent().run(spec, sub, item_code="T-1")


def check(env, code):
    return next(c for c in env.result["checks"] if c["req_code"] == code)


# ---- A4-02 comparator grammar
@pytest.mark.parametrize("text,op,val", [
    ("Rated voltage: >= 15 kV", "min", "15"), ("Rated voltage: ≥ 15 kV", "min", "15"),
    ("Fault level: <= 31.5 kA", "max", "31.5"), ("Fault level: ≤ 31.5 kA", "max", "31.5"),
    ("Rated voltage: min. 15 kV", "min", "15"), ("Temperature: max. 50 C", "max", "50"),
    ("Rated voltage: not exceeding 36 kV", "max", "36"),
])
def test_comparator_grammar(text, op, val):
    m = _MINMAX.search(text)
    assert m, text
    got_op = "min" if re.match(r"(minimum|min\.?|at least|not less than|>=|≥)", m.group(1), re.I) else "max"
    assert (got_op, m.group(2)) == (op, val)


def test_ge_clause_is_checked_not_dropped(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: >= 15 kV"], ["Rated voltage: 12 kV"])
    assert check(env, "1.1")["verdict"] == DEVIATES
    assert env.result["overall"] == "REVISE_AND_RESUBMIT"


# ---- A4-01 a technical clause the rules cannot parse is never silently approved
def test_unparsed_technical_clause_blocks_approval(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "1.5 Lightning impulse withstand voltage 95 kV peak"],
              ["Rated voltage: 17.5 kV"])
    c = check(env, "1.5")
    assert c["verdict"] == NEEDS_REVIEW and c["operator"] == "unassessed"
    assert env.result["overall"] != "APPROVED"
    assert env.result["coverage"] == {"checked": 1, "total": 2, "not_assessed": 1}


def test_commercial_scope_line_is_not_flagged(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV", "2.1 Freight to site in vendor scope"], ["Rated voltage: 17.5 kV"])
    assert all(c["operator"] != "unassessed" for c in env.result["checks"])
    assert env.result["coverage"]["not_assessed"] == 0


# ---- A4-06 "or equivalent" in the submittal is a claim, not a match
def test_or_equivalent_goes_to_review(tmp_path):
    env = run(tmp_path, ["1.1 Rated voltage: minimum 15 kV"], ["Rated voltage: 17.5 kV or equivalent"])
    c = check(env, "1.1")
    assert c["verdict"] == NEEDS_REVIEW and "EQUIVALENT_CLAIMED" in c["rule"]


# ---- A4-05 IP rating compared digit by digit
@pytest.mark.parametrize("spec,sub,want", [
    ("IP4X", "IP42", COMPLIES), ("IP42", "IP4X", NEEDS_REVIEW), ("IP54", "IP4X", DEVIATES),
    ("IP65", "IP66", COMPLIES), ("IP66", "IP67", NEEDS_REVIEW), ("IP65", "IP55", DEVIATES),
    ("IP54", "IP55", COMPLIES), ("IP4X", "IP2X", DEVIATES), ("IP65", "IP65", COMPLIES),
])
def test_ip_digitwise(spec, sub, want):
    assert decide("one_of_or_better", spec, None, sub, None).verdict == want
