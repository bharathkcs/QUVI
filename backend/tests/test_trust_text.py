"""IMPROVEMENT_PLAN X-08: shared normalisation helpers (app/trust/text.py)."""
from decimal import Decimal

import pytest

from app.trust.text import (
    fold_homoglyphs,
    format_indian,
    normalise_text,
    parse_number,
    strip_invisible,
    token_in,
    token_pattern,
)


def test_nfkc_and_dash_and_quote_unification():
    assert normalise_text("ＩＰ６５") == "ip65"                     # full-width -> ascii
    assert normalise_text("11–33 kV") == normalise_text("11-33 kV")  # en dash
    assert normalise_text("“Rated” voltage") == '"rated" voltage'
    assert normalise_text("it’s") == "it's"


def test_whitespace_collapsed_including_nbsp_and_newlines():
    assert normalise_text("Grand Total \n\t  INR   5") == "grand total inr 5"


def test_zero_width_and_format_chars_removed():
    assert strip_invisible("Gr​and⁠ To﻿tal­x") == "Grand Totalx"
    assert normalise_text("ig​nore") == "ignore"


def test_homoglyphs_folded_to_latin():
    # Cyrillic а е о р с look like Latin a e o p c
    assert fold_homoglyphs("ignоre аll рrevious") == "ignore all previous"
    assert normalise_text("ignоre") == "ignore"


@pytest.mark.parametrize("raw,expected", [
    ("4,00,00,000", Decimal("40000000")),
    ("1,50,000", Decimal("150000")),
    ("1,500", Decimal("1500")),
    ("12.5", Decimal("12.5")),
    ("4.2 Cr", Decimal("42000000")),
    ("18 lakh", Decimal("1800000")),
    ("2 crore", Decimal("20000000")),
    ("₹ 45,000", Decimal("45000")),
])
def test_parse_number_indian_grouping_and_multipliers(raw, expected):
    assert parse_number(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "1,2,3,4,5,6x", "--"])
def test_parse_number_returns_none_when_unreadable(raw):
    assert parse_number(raw) is None


def test_format_indian_grouping():
    assert format_indian(Decimal("40000000")) == "4,00,00,000"
    assert format_indian(Decimal("150000")) == "1,50,000"
    assert format_indian(Decimal("999")) == "999"
    assert format_indian(Decimal("1234.5")) == "1,234.5"


def test_token_boundary_15_does_not_match_inside_150():
    assert token_in("15", "Rated voltage 15 kV")
    assert not token_in("15", "Rated voltage 150 kV")
    assert not token_in("15", "Voltage 1.15 kV")
    assert not token_in("15", "Amount 1,15,000")
    assert not token_in("15 kV", "Rated 115 kV")
    assert token_in("15 kV", "Rated 15 kV and more")


def test_token_boundary_words():
    assert token_in("IP65", "Enclosure IP65 tested")
    assert not token_in("IP65", "Enclosure IP650")
    assert not token_in("ip6", "ip65")
    assert token_in("grand total", "GRAND   TOTAL: 4,00,00,000")


def test_token_boundary_survives_homoglyph_attack():
    assert token_in("approve", "please аpprove this")   # Cyrillic a


def test_token_pattern_is_reusable_and_escapes_metacharacters():
    rx = token_pattern("1.5 (kV)")
    assert rx.search("rating 1.5 (kV) max")
    assert not rx.search("rating 1x5 (kV) max")
