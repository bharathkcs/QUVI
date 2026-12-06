"""A3 extraction weak spots: split table cells, bare amounts in a currency table, European number format,
non-breaking spaces and superseded revisions. All documents are synthetic and built in memory."""
import pytest

from app.agents.a3_bid_leveling.extract import drop_superseded, extract_bid
from app.parsing.pdf import Line, Page, ParsedDocument
from app.rules.leveling_rules import priced_amounts


def doc(name: str, lines: list[str]) -> ParsedDocument:
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i)) for i, t in enumerate(lines)]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64], [Page(1, ls)])


def test_total_label_and_amount_in_separate_cells_are_joined():
    d = doc("a", ["Quotation - Vendor A (SYNTHETIC)", "Price schedule - INR", "Total (ex-GST)", "25,302,200"])
    vb = extract_bid(d, 60)
    assert vb.quoted_total == 25_302_200 and vb.total_labelled and vb.total_currency == "INR"


def test_bare_total_in_a_foreign_currency_table_takes_the_table_currency():
    d = doc("b", ["Quotation - Vendor B (SYNTHETIC)", "Price schedule - GBP", "Total (excl. VAT and duties)", "438,960"])
    vb = extract_bid(d, 60)
    assert vb.quoted_total == 438_960 and vb.total_currency == "GBP"


def test_spreadsheet_style_total_row_is_read_as_a_price():
    d = doc("c", ["Quotation - Vendor C (SYNTHETIC)", "Item Description Qty Unit price (INR) Amount (INR)",
                  "Basic total (ex-GST) 22206500", "GST @ 18% 3997170", "Grand total including GST 26203670"])
    assert extract_bid(d, 60).quoted_total == 26_203_670


@pytest.mark.parametrize("text,expected", [("EUR 457.380,00", 457_380.0), ("USD 559,380.00", 559_380.0),
                                           ("USD 1,234,567", 1_234_567.0), ("EUR 1.234.567", 1_234_567.0),
                                           ("GBP 12,50", 12.5)])
def test_foreign_amount_formats_read_as_intended(text, expected):
    assert priced_amounts(text)[0][0] == pytest.approx(expected)


def test_non_breaking_spaces_do_not_hide_the_tax_statement():
    d = doc("d", ["Quotation - Vendor D (SYNTHETIC)", "Total\xa0price,\xa0inclusive\xa0of\xa0GST\xa0@\xa018%:\xa0INR\xa037,191,122"])
    vb = extract_bid(d, 60)
    assert vb.tax_basis == "incl_gst" and vb.tax_rate == 0.18 and vb.quoted_total == 37_191_122


def _bid(name, ref, date, extra=()):
    return extract_bid(doc(name, ["Quotation - Vendor X (SYNTHETIC)", *extra, f"Ref: {ref}   Date: {date}", "Total: INR 100,000"]), 60)


def test_revision_that_supersedes_a_reference_replaces_the_original():
    orig = _bid("o", "SE/Q/26/887", "2026-11-02")
    rev = _bid("r", "SE/Q/26/887/R1", "2026-11-13", ["Revision 1: this revised offer supersedes our quotation SE/Q/26/887 in full."])
    kept, notes = drop_superseded([orig, rev])
    assert kept == [rev] and notes


def test_same_vendor_dated_quotes_without_supersedes_are_all_kept_for_buyer_review():
    # policy (overfit audit revert): dates alone never decide which quote is live; only an explicit "supersedes <ref>"
    old, new = _bid("o", "A/1", "2026-01-01"), _bid("n", "A/2", "2026-03-01")
    kept, notes = drop_superseded([new, old])
    assert len(kept) == 2 and len({v.name for v in kept}) == 2 and any("buyer review" in n.lower() for n in notes)


def test_different_vendors_are_all_kept():
    a = extract_bid(doc("a", ["Quotation - Vendor A (SYNTHETIC)", "Total: INR 1,00,000"]), 60)
    b = extract_bid(doc("b", ["Quotation - Vendor B (SYNTHETIC)", "Total: INR 1,00,000"]), 60)
    assert drop_superseded([a, b]) == ([a, b], [])


# ---- review findings: supersession must never silently drop priced data
def _letter(name, date):
    lines = ["Quotation - Vendor X (SYNTHETIC)", f"Ref: L/{name}   Date: {date}", "Clarification: delivery stays 12 weeks."]
    return extract_bid(doc(name, lines), 60)


def test_priced_quote_is_kept_when_a_later_unpriced_letter_arrives():
    quote, letter = _bid("q", "A/1", "2026-01-01"), _letter("l", "2026-03-01")
    kept, notes = drop_superseded([quote, letter])
    assert quote in kept and notes


def test_undated_duplicate_priced_documents_are_both_kept_and_flagged():
    a = extract_bid(doc("a", ["Quotation - Vendor X (SYNTHETIC)", "Total: INR 100,000"]), 60)
    b = extract_bid(doc("b", ["Quotation - Vendor X (SYNTHETIC)", "Total: INR 90,000"]), 60)
    kept, notes = drop_superseded([a, b])
    assert len(kept) == 2 and len({v.name for v in kept}) == 2 and any("review" in n.lower() for n in notes)


def test_supersede_text_in_an_older_document_cannot_drop_a_newer_one():
    old = _bid("o", "SE/Q/26/887", "2026-11-13", ["This offer supersedes quotation SE/Q/26/999."])
    new = _bid("n", "SE/Q/26/999", "2026-11-20")
    kept, _ = drop_superseded([old, new])
    assert new in kept


def test_long_line_with_supersedes_text_is_handled_quickly(monkeypatch):
    """Deterministic work bound instead of wall-clock: the supersedes pattern is only ever evaluated over a window of
    at most SUPERSEDE_WINDOW characters per keyword, however long (or keyword-dense) the vendor's line is."""
    from app.agents.a3_bid_leveling import extract as ex
    spans: list[int] = []
    real = ex._SUPERSEDES

    class _Spy:
        def match(self, text, pos=0, endpos=None):
            end = len(text) if endpos is None else endpos
            spans.append(end - pos)
            return real.match(text, pos, end)

        def __getattr__(self, name):                   # any unbounded use (search/finditer) fails loudly
            raise AssertionError(f"unbounded _SUPERSEDES.{name} call")

    monkeypatch.setattr(ex, "_SUPERSEDES", _Spy())
    big = "supersedes " + "ab-" * 200_000 + " supersedes ab-" * 300
    bids = [_bid("o", "A/1", "2026-01-01", [big]), _bid("n", "A/2", "2026-02-01")]
    kept, _ = drop_superseded(bids)
    assert len(kept) == 2                            # no real reference in the junk: nothing is superseded, both kept
    assert spans and max(spans) <= ex.SUPERSEDE_WINDOW
    # a genuine reference later on a long line is still found
    rev = _bid("r", "A/1/R1", "2026-03-01", ["x" * 1500 + " this offer supersedes our quotation A/1/0001 in full"])
    orig = _bid("p", "A/1/0001", "2026-01-01")
    assert drop_superseded([orig, rev])[0] == [rev]


def test_bare_amount_without_a_currency_header_is_flagged_as_assumed():
    d = doc("e", ["Quotation - Vendor E (SYNTHETIC)", "Total (ex-GST)", "25,302,200"])
    assert extract_bid(d, 60).currency_assumed is True
    h = doc("f", ["Quotation - Vendor F (SYNTHETIC)", "Price schedule - INR", "Total (ex-GST)", "25,302,200"])
    assert extract_bid(h, 60).currency_assumed is False


@pytest.mark.parametrize("text,expected", [("EUR 1.234", 1234.0), ("USD 1,234", 1234.0), ("EUR 1.234,567", 1234.567),
                                           ("USD 1,234.567", 1234.567), ("EUR 1,234,567.89", 1_234_567.89)])
def test_plain_number_uses_the_later_separator_as_decimal_mark(text, expected):
    assert priced_amounts(text)[0][0] == pytest.approx(expected)


# ---- ranking policy coverage
from app.rules.leveling_rules import rank_vendors  # noqa: E402


def _v(name, total, weeks):
    return {"name": name, "leveled_total": total, "delivery_weeks": weeks, "validity_days": 60, "eligible": True}


def test_cheapest_bid_with_unstated_delivery_wins_the_band_even_if_a_faster_bid_exists():
    ranked = rank_vendors([_v("A", 100.0, None), _v("B", 100.5, 4)], critical_path=True)
    assert ranked[0]["name"] == "A"


def test_implausible_vendor_stated_delivery_cannot_win_the_band():
    ranked = rank_vendors([_v("A", 100.0, 20), _v("B", 100.5, 0)], critical_path=True)
    assert ranked[0]["name"] == "A"


def test_delivery_advantage_setting_is_range_validated():
    from pydantic import ValidationError
    from app.config import Settings
    with pytest.raises(ValidationError):
        Settings(tie_delivery_advantage_weeks=0)
    with pytest.raises(ValidationError):
        Settings(tie_delivery_advantage_weeks=-3)


def test_supersedes_with_an_earlier_date_does_not_drop_anything():
    orig = _bid("o", "SE/Q/26/887", "2026-11-13")
    rev = _bid("r", "SE/Q/26/887/R1", "2026-11-02", ["This offer supersedes our quotation SE/Q/26/887."])
    kept, _ = drop_superseded([orig, rev])
    assert len(kept) == 2


# ---- header-currency detector (any header/title cell naming exactly one currency)
from app.agents.a3_bid_leveling.extract import header_currency  # noqa: E402


@pytest.mark.parametrize("text,expected", [("Price schedule - GBP", "GBP"), ("Amount (EUR)", "EUR"), ("All prices in USD", "USD"),
                                           ("Unit price (INR) Amount (INR)", "INR"), ("Rates in £", "GBP"), ("Figures in ₹", "INR"),
                                           ("Prices in USD or EUR", None), ("Total (ex-GST) 25,302,200", None),
                                           ("Delivery 20 weeks", None), ("USD 12,500 freight", None)])
def test_header_currency_names_exactly_one_currency_and_no_figures(text, expected):
    assert header_currency(text) == expected


def test_title_cell_with_a_symbol_sets_the_currency_of_bare_amounts():
    d = doc("g", ["Quotation - Vendor G (SYNTHETIC)", "Commercial summary (all figures in €)", "Total (ex-GST)", "412,000"])
    vb = extract_bid(d, 60)
    assert vb.quoted_total == 412_000 and vb.total_currency == "EUR" and vb.currency_assumed is False


def test_header_applies_only_to_the_table_below_it():
    d = doc("h", ["Quotation - Vendor H (SYNTHETIC)", "Total (ex-GST)", "25,302,200", "Annex: spares rates in USD"])
    vb = extract_bid(d, 60)
    assert vb.total_currency == "INR" and vb.currency_assumed is True


def test_header_naming_two_currencies_leaves_the_currency_assumed():
    d = doc("i", ["Quotation - Vendor I (SYNTHETIC)", "Prices in USD / EUR", "Total (ex-GST)", "412,000"])
    assert extract_bid(d, 60).currency_assumed is True


# ---- implausible vendor-stated delivery: kept, flagged, no tie-break advantage
@pytest.mark.parametrize("weeks", [0, 150])
def test_implausible_delivery_is_kept_and_flagged(weeks):
    d = doc("j", ["Quotation - Vendor J (SYNTHETIC)", f"Delivery: {weeks} weeks from approved drawings.", "Total: INR 100,000"])
    vb = extract_bid(d, 60)
    assert vb.delivery_weeks == weeks and vb.delivery_flagged and vb.delivery_line is not None


def test_plausible_delivery_is_not_flagged():
    d = doc("k", ["Quotation - Vendor K (SYNTHETIC)", "Delivery: 20 weeks from approved drawings.", "Total: INR 100,000"])
    vb = extract_bid(d, 60)
    assert vb.delivery_weeks == 20 and not vb.delivery_flagged


def test_cheapest_bid_with_implausible_delivery_still_wins_on_price():
    ranked = rank_vendors([_v("A", 100.0, 300), _v("B", 100.5, 10)], critical_path=True)
    assert ranked[0]["name"] == "A"


def test_flagged_delivery_cannot_win_the_band_even_if_far_faster():
    ranked = rank_vendors([_v("A", 100.0, 30), _v("B", 100.5, 0.5)], critical_path=True)
    assert ranked[0]["name"] == "A"
