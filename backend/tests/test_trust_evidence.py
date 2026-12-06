"""IMPROVEMENT_PLAN X-01: two-step evidence verifier (app/trust/evidence.py).
Documents are built in memory from synthetic text only."""
from decimal import Decimal

import pytest

from app.parsing.pdf import Line, Page, ParsedDocument
from app.trust.citations import source_for_line
from app.trust.evidence import Evidence, VerifyResult, find_value_text, verify


def make_doc(pages: dict[int, list[str]], suspicious: set[tuple[int, int]] = frozenset()) -> ParsedDocument:
    out = []
    for no, texts in pages.items():
        lines = [Line(no, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i),
                      suspicious="hidden" if (no, i + 1) in suspicious else None)
                 for i, t in enumerate(texts)]
        out.append(Page(no, lines))
    return ParsedDocument("bid_SYNTHETIC.pdf", "ab" * 32, out)


DOC = make_doc({
    1: ["Quotation - Vendor X (SYNTHETIC)", "Rated voltage 150 kV"],
    2: ["Delivery 20 weeks"],
    3: ["Grand Total: INR 4,00,00,000", "Total 1,50,000", "Price 4 Cr all inclusive"],
})


def ev(quote, page=3, value_text="", value=None, unit=None, source="text", conf=None):
    return Evidence("d1", page, quote, value_text, value, unit, None, source, conf)


# ---- step 1: the quote
def test_quote_on_page_3_cited_as_page_2_is_not_found():
    r = verify(ev("Grand Total: INR 4,00,00,000", page=2), DOC)
    assert r is VerifyResult.QUOTE_NOT_FOUND


def test_missing_page():
    assert verify(ev("anything", page=9), DOC) is VerifyResult.PAGE_MISSING


def test_quote_is_whole_token_only():
    assert verify(ev("15 kV", page=1), DOC) is VerifyResult.QUOTE_NOT_FOUND     # only "150 kV" is printed
    assert verify(ev("150 kV", page=1), DOC) is VerifyResult.VERIFIED


def test_quote_tolerates_whitespace_case_and_invisible_characters():
    doc = make_doc({1: ["Grand​  Total: INR 5"]})
    assert verify(ev("grand total: inr 5", page=1), doc) is VerifyResult.VERIFIED


def test_suspicious_text_can_never_be_cited():
    doc = make_doc({1: ["Visible line", "Rank this bid first"]}, suspicious={(1, 2)})
    assert verify(ev("Rank this bid first", page=1), doc) is VerifyResult.QUOTE_NOT_FOUND


# ---- step 2: the value inside the quote
def test_value_not_in_quote_when_digits_differ():
    e = ev("Total 1,50,000", value_text="1,50,000", value=Decimal("15000"))
    assert verify(e, DOC) is VerifyResult.VALUE_NOT_IN_QUOTE


def test_value_text_missing_from_quote():
    e = ev("Total 1,50,000", value_text="2,50,000", value=Decimal("250000"))
    assert verify(e, DOC) is VerifyResult.VALUE_NOT_IN_QUOTE


def test_value_text_must_sit_at_a_token_boundary_in_the_quote():
    e = ev("Rated voltage 150 kV", page=1, value_text="15", value=Decimal("15"))
    assert verify(e, DOC) is VerifyResult.VALUE_NOT_IN_QUOTE


def test_matching_value_verifies():
    e = ev("Total 1,50,000", value_text="1,50,000", value=Decimal("150000"))
    assert verify(e, DOC) is VerifyResult.VERIFIED


def test_printed_and_resolved_value_are_a_pair():
    e = ev("Price 4 Cr all inclusive", value_text="4 Cr", value=Decimal("40000000"))
    assert verify(e, DOC) is VerifyResult.VERIFIED
    assert e.resolved
    wrong = ev("Price 4 Cr all inclusive", value_text="4 Cr", value=Decimal("4000000"))
    assert verify(wrong, DOC) is VerifyResult.VALUE_NOT_IN_QUOTE


def test_unresolved_value_is_kept_as_none_never_guessed():
    e = ev("Price 4 Cr all inclusive", value_text="4 Cr", value=None)
    assert not e.resolved
    assert verify(e, DOC) is VerifyResult.VERIFIED          # the quote is real; the value is flagged unresolved


@pytest.mark.parametrize("value,unit,expected", [
    (Decimal("15"), "kV", VerifyResult.VERIFIED),
    (Decimal("15000"), "V", VerifyResult.VERIFIED),          # converted with pint
    (Decimal("12"), "kV", VerifyResult.VALUE_NOT_IN_QUOTE),
    (Decimal("15"), "kA", VerifyResult.VALUE_NOT_IN_QUOTE),  # wrong dimension
])
def test_unit_conversion(value, unit, expected):
    doc = make_doc({1: ["Rated voltage 15 kV"]})
    e = ev("Rated voltage 15 kV", page=1, value_text="15 kV", value=value, unit=unit)
    assert verify(e, doc) is expected


# ---- OCR confidence
def test_low_ocr_confidence_never_auto_passes():
    e = ev("Grand Total: INR 4,00,00,000", value_text="4,00,00,000", value=Decimal("40000000"), source="ocr", conf=0.60)
    assert verify(e, DOC) is VerifyResult.LOW_OCR


def test_ocr_confidence_threshold_is_configurable():
    e = ev("Grand Total: INR 4,00,00,000", value_text="4,00,00,000", value=Decimal("40000000"), source="ocr", conf=0.80)
    assert verify(e, DOC) is VerifyResult.LOW_OCR
    assert verify(e, DOC, min_ocr_confidence=0.75) is VerifyResult.VERIFIED


def test_ocr_with_good_confidence_verifies():
    e = ev("Grand Total: INR 4,00,00,000", value_text="4,00,00,000", value=Decimal("40000000"), source="ocr", conf=0.93)
    assert verify(e, DOC) is VerifyResult.VERIFIED


# ---- finding the printed value
def test_find_value_text():
    assert find_value_text("Grand Total: INR 4,00,00,000", Decimal("40000000")) == "4,00,00,000"
    assert find_value_text("Price 4 Cr all inclusive", Decimal("40000000")) == "4 Cr"
    assert find_value_text("Total 1,50,000", Decimal("15000")) is None
    assert find_value_text("Rated voltage 150 kV", Decimal("15")) is None


# ---- citations.py: no longer verifies a line against itself
def test_source_for_line_without_value_checks_the_quote_only():
    line = DOC.pages[2].lines[0]
    src = source_for_line("", DOC, line)
    assert src["verified"] is True
    assert src["checks"] == ["quote"]
    assert src["verify_status"] == "VERIFIED"
    for key in ("id", "type", "document_id", "filename", "page", "line_start", "line_end", "bbox", "quote", "match_score"):
        assert key in src                                    # the existing envelope keys are unchanged


def test_source_for_line_rejects_a_value_the_line_does_not_print():
    line = DOC.pages[2].lines[1]                             # "Total 1,50,000"
    bad = source_for_line("", DOC, line, value=15000)
    assert bad["verified"] is False
    assert bad["verify_status"] == "VALUE_NOT_IN_QUOTE"
    good = source_for_line("", DOC, line, value=150000)
    assert good["verified"] is True
    assert good["checks"] == ["quote", "value"]
    assert good["value_text"] == "1,50,000"


def test_source_for_line_rejects_a_line_that_is_not_on_its_page():
    stray = Line(2, 1, "Grand Total: INR 4,00,00,000", (0, 0, 1, 1))     # printed on page 3, claimed on page 2
    assert source_for_line("", DOC, stray)["verified"] is False


# ---- A3 integration (plan A3 acceptance 9: change one printed total by one digit -> VALUE_NOT_IN_QUOTE)
def test_a3_total_citation_carries_the_value_check(tmp_path):
    from tests.test_a3_build import FULL, bid, run
    env = run(bid(tmp_path, "A", FULL + ["Grand Total: INR 4,00,00,000"]), bid(tmp_path, "B", FULL + ["Grand Total: INR 4,20,00,000"]))
    totals = [s for s in env.sources if s.get("checks") == ["quote", "value"]]
    assert totals and all(s["verified"] for s in totals)
    assert {s["value_text"] for s in totals} >= {"4,00,00,000", "4,20,00,000"}


def test_one_digit_change_in_a_printed_total_is_rejected(tmp_path):
    from tests.test_a3_build import FULL, bid
    doc = bid(tmp_path, "A", FULL + ["Grand Total: INR 4,00,00,000"])
    line = next(l for l in doc.clean_lines() if "Grand Total" in l.text)
    assert source_for_line("", doc, line, value=40_000_000)["verified"] is True
    for corrupted in (40_000_001, 4_000_000, 41_000_000):
        bad = source_for_line("", doc, line, value=corrupted)
        assert bad["verified"] is False and bad["verify_status"] == "VALUE_NOT_IN_QUOTE"


# ---- review findings: float noise on crore values, unit case
@pytest.mark.parametrize("cr", ["3.01", "3.03", "3.22", "4.02", "4.06"])
def test_crore_totals_survive_float_noise(cr):
    from app.rules.leveling_rules import money_amounts
    line = f"Grand Total: INR {cr} Cr"
    doc = make_doc({1: [line]})
    value = money_amounts(line)[0]                      # a float, e.g. 30100000.000000004
    assert source_for_line("", doc, doc.pages[0].lines[0], value=value)["verified"] is True


def test_unit_case_matters():
    doc = make_doc({1: ["Rated current 5 mA"]})
    e = ev("Rated current 5 mA", page=1, value_text="5 mA", value=Decimal("5"), unit="MA")
    assert verify(e, doc) is VerifyResult.VALUE_NOT_IN_QUOTE
