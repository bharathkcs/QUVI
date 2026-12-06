"""A5-03: quote basis + lead-time text parser (calendar weeks, quarters, durations, ranges, 'from X' anchors).
Ambiguous dates are flagged, never guessed."""
from datetime import date

import pytest

from app.agents.a5_lead_time.quote_parser import BASES, parse_quote

REF = date(2027, 1, 4)


def test_cw_ex_works_acceptance():
    p = parse_quote("CW 32 2027 ex-works", ref_date=REF)
    assert p.basis == "ex_works"
    assert p.date_range == (date(2027, 8, 9), date(2027, 8, 15))       # ISO week 32 of 2027, Monday..Sunday
    assert p.ambiguous is False and p.parsed_from == "CW 32 2027 ex-works"
    assert p.weeks == pytest.approx((date(2027, 8, 15) - REF).days / 7, abs=0.01)


def test_quarter_and_range_and_anchor():
    q = parse_quote("Delivery Q3 2027, FOB Shanghai", ref_date=REF)
    assert q.basis == "fob" and q.date_range == (date(2027, 7, 1), date(2027, 9, 30))
    r = parse_quote("8-10 weeks from drawing approval")
    assert r.weeks == 10 and r.weeks_range == (8, 10)
    assert r.basis == "from_drawing_approval" and r.anchor == "drawing_approval"
    d = parse_quote("ex works 16 weeks from receipt of advance")
    assert d.weeks == 16 and d.basis == "ex_works" and d.anchor == "advance"


@pytest.mark.parametrize("text,weeks", [("16 weeks", 16), ("112 days", 16), ("6 months", 26.0), ("12 wks ARO", 12),
                                        ("10 to 12 weeks", 12), ("14–16 weeks from PO", 16)])
def test_durations(text, weeks):
    assert parse_quote(text).weeks == pytest.approx(weeks, abs=0.01)


def test_basis_words():
    assert parse_quote("20 weeks delivered to site").basis == "delivered"
    assert parse_quote("20 weeks DDP Chennai").basis == "delivered"
    assert parse_quote("20 weeks from PO").basis == "from_po"
    assert parse_quote("20 weeks").basis is None
    assert set(BASES) == {"ex_works", "fob", "delivered", "from_po", "from_drawing_approval", "from_advance"}


def test_ambiguous_date_flagged_not_guessed():
    p = parse_quote("Ready 03/04 ex works", ref_date=REF)
    assert p.ambiguous is True and p.date_range is None and p.weeks is None
    assert any("03/04" in r for r in p.reasons)
    ok = parse_quote("Ready 25/04/2027", ref_date=REF)                   # day > 12: only one reading
    assert ok.ambiguous is False and ok.date_range == (date(2027, 4, 25), date(2027, 4, 25))
    iso = parse_quote("ship 2027-05-03", ref_date=REF)
    assert iso.date_range == (date(2027, 5, 3), date(2027, 5, 3)) and not iso.ambiguous


def test_calendar_week_without_year_is_flagged():
    p = parse_quote("CW 12", ref_date=REF)
    assert p.ambiguous is True and p.date_range is None


def test_nothing_readable():
    p = parse_quote("to be confirmed")
    assert p.weeks is None and p.date_range is None and p.basis is None and not p.ambiguous
