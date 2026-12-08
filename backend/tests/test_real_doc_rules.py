"""TRACK03 Step 4: extraction rules for wording seen on real US quotes. Synthetic text only: every name, number and phrase
here is made up; nothing is keyed to a real file or vendor."""
from __future__ import annotations

import pymupdf
import pytest

from app.agents.a3_bid_leveling.extract import extract_bid, vendor_name
from app.parsing.garble import is_garbled
from app.parsing.pdf import Line, Page, ParsedDocument, parse_pdf
from app.rules.leveling_rules import priced_amounts


def _doc(*pages: list[str]) -> ParsedDocument:
    out = []
    for no, lines in enumerate(pages, start=1):
        ls = [Line(no, i + 1, t, (50.0, 40.0 + 14 * i, 400.0, 52.0 + 14 * i)) for i, t in enumerate(lines)]
        out.append(Page(no, ls))
    return ParsedDocument("bid_SYNTHETIC.pdf", "a" * 64, out)


def _shift(text: str) -> str:
    """Text as a broken font mapping prints it: every glyph 29 code points down, spaces lost."""
    return "".join(chr(ord(c) - 29) for c in text if c != " ")


# ---------------------------------------------------------------- delivery
@pytest.mark.parametrize("line, weeks, rng", [
    ("Lead Time: 18-20 Weeks ARO", 20, (18, 20)),
    ("120/240 Volts, 1 Phase, 60HZ LEAD TIME 12-15 WEEKS", 15, (12, 15)),
    ("Pump skid, 9-11 weeks from order date", 11, (9, 11)),
    ("DELIVERY - Estimate 6-8 weeks after written release to the seller.", 8, (6, 8)),
    ("Lead Time to Ship: In stock, 5-7 business days", 1, (1, 1)),
    ("Ships 10 weeks after approval of drawings", 10, (10, 10)),
])
def test_delivery_phrases_on_us_quotes(line: str, weeks: int, rng: tuple[int, int]) -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", line, "Total: $10,000.00"]), None)
    assert vb.delivery_weeks == weeks
    assert vb.delivery_range == rng
    assert vb.delivery_line is not None and vb.delivery_line.text == line


def test_delivery_value_on_the_line_after_its_label() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Estimated Lead Time", "Model X1 unit", "7-9 weeks",
                           "Total: $10,000.00"]), None)
    assert vb.delivery_range == (7, 9)


def test_first_delivery_statement_wins_and_several_are_flagged() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Submittals, 2-3 weeks after notice to proceed",
                           "Main unit, 30-32 weeks from order date", "Switch, 10-12 weeks from order date"]), None)
    assert vb.delivery_range == (30, 32)           # submittal turnaround is not delivery
    assert vb.delivery_multiple is True


def test_warranty_months_after_start_up_are_not_a_delivery_period() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)",
                           "shipment from its factory or 48 months after start-up, whichever comes first"]), None)
    assert vb.delivery_weeks is None


# ---------------------------------------------------------------- validity
@pytest.mark.parametrize("line, days", [
    ("This proposal is good for 45-days from date of issue.", 45),
    ("this Quote is valid for a maximum period of twenty (20) days from the date", 20),
    ("Quote Validity: 15 Days", 15),
    ("Quote is Valid 25 Days", 25),
])
def test_validity_phrases(line: str, days: int) -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", line]), None)
    assert vb.validity_days == days
    assert vb.validity_conflict is False


def test_two_different_validity_statements_are_flagged() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Quote Validity: 40 Days", "Pricing is good for 5 days."]), None)
    assert vb.validity_days == 40 and vb.validity_conflict is True


def test_two_expiry_dates_are_flagged() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Quotation Expires: 03/14/2031",
                           "This quote automatically expires: 02/27/2031"]), None)
    assert vb.validity_conflict is True


def test_same_validity_repeated_is_not_a_conflict() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Quote is valid for 30 days", "Valid for 30 days."]), None)
    assert vb.validity_conflict is False


# ---------------------------------------------------------------- warranty
@pytest.mark.parametrize("line, months", [
    ("Standard 3-Year Limited Warranty", 36),
    ("(2) Year Warranty", 24),
    ("EXTENDED PROGRAM 6 EXTENDED YR WARRANTY", 72),
    ("Warranty: 18 months from start-up", 18),
])
def test_warranty_forms(line: str, months: int) -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", line]), None)
    assert vb.warranty_months == months


def test_first_warranty_statement_is_the_main_one() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "(4) Year Warranty", "Trailer: (1) Year Warranty"]), None)
    assert vb.warranty_months == 48


# ---------------------------------------------------------------- currency
def test_dollar_sign_alone_is_read_as_usd_and_marked_assumed() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total: $12,345.00"]), None)
    assert vb.total_currency == "USD" and vb.quoted_total == 12345.0
    assert vb.dollar_assumed is True


def test_usd_printed_is_not_assumed() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Quote Total USD $ 12,345.00"]), None)
    assert vb.dollar_assumed is False


@pytest.mark.parametrize("text", ["RS232, RS485 and CAN remote ports", "Network: RS-485, twisted pair", "RS-422 link"])
def test_serial_port_names_are_not_rupees(text: str) -> None:
    assert priced_amounts(text) == []


def test_rupee_amounts_still_read() -> None:
    assert priced_amounts("Total Rs. 4,50,000") == [(450000.0, "INR")]
    assert priced_amounts("Rs 485") == [(485.0, "INR")]


# ---------------------------------------------------------------- rating
@pytest.mark.parametrize("line, rating", [
    ("New X-9,275KW standby set", (275.0, "kW")),
    ("Pad Mounted Transformer 750 kVA", (750.0, "kVA")),
    ("60 Hz, 180 ekW package", (180.0, "kW")),
])
def test_rating_is_the_first_stated(line: str, rating: tuple[float, str]) -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", line, "Spare 90 kW unit"]), None)
    assert vb.rating == rating


def test_no_rating_when_none_stated() -> None:
    assert extract_bid(_doc(["Widget Works Inc. (synthetic)", "600 Amps switch"]), None).rating is None


# ---------------------------------------------------------------- supplier name
def test_supplier_from_sign_off_not_the_addressee() -> None:
    doc = _doc(["May 1, 2031", "Quote Number: 0001", "Pat Example", "Town of Exampleton", "Dear Pat,",
                "Thank you for considering Northwind Coils for your needs. Northwind Coils offers service.",
                "Sincerely,", "Sam Sample", "Sales Representative", "Northwind Coils"])
    assert vendor_name(doc) == "Northwind Coils"


def test_supplier_from_proposal_of() -> None:
    doc = _doc(["SECTION 00400 - PROPOSAL", "PROJECT IDENTIFICATION: Example Pump Station",
                "Proposal of Bluebird Sales & Service (hereinafter called \"Proposer\")"])
    assert vendor_name(doc) == "Bluebird Sales & Service"


def test_supplier_from_division_of_letterhead() -> None:
    doc = _doc(["CONSENT AGENDA #7.", "MEMORANDUM"], ["Redfern Power  Sales, Service & Rental",
                                                  "Division of Redfern Electric Company", "To:", "City of Example"])
    assert vendor_name(doc) == "Redfern Electric Company"


def test_supplier_from_repeated_footer() -> None:
    foot = "Kestrel Transformers, PO Box 12 Example UT 84000, Ph: 555-0100"
    doc = _doc(["Quotation No: 1-01", "Example Water District", "Pad Mounted Transformer", foot],
               ["Terms", "Pricing applies.", foot])
    assert vendor_name(doc) == "Kestrel Transformers"


def test_addressee_lines_are_never_the_supplier() -> None:
    doc = _doc(["Date: June 1, 2031", "To: (CITY OF EXAMPLE)", "Attn: PAT EXAMPLE", "Reference: CITY OF EXAMPLE"])
    assert vendor_name(doc) == doc.filename        # no supplier found: the file name, never the buyer


def test_document_title_is_not_a_supplier() -> None:
    doc = _doc(["Detail Bill of Material", "Page 1 of 2", "Project Name:", "Example - IFS", "General Order"])
    assert vendor_name(doc) == doc.filename


# ---------------------------------------------------------------- garbled text
def test_shifted_font_text_is_detected() -> None:
    assert is_garbled(_shift("Approved and released for production"))
    assert is_garbled(_shift("Requested delivery address"))


@pytest.mark.parametrize("text", ["Approved and released for production", "SG0100AG269.0N18HBYYG",
                                  "Darrell Example  pat@example.com  (555) 010-0100", "480Y/277V 3-Phase 4-Wire"])
def test_normal_text_and_model_numbers_are_not_garbled(text: str) -> None:
    assert not is_garbled(text)


def test_cid_glyph_text_is_garbled() -> None:
    assert is_garbled("(cid:12)(cid:34)(cid:56)(cid:78)(cid:90)")


def test_garbled_page_is_reported_and_its_numbers_never_read(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.parsing.ocr.available", lambda: False)   # no OCR engine: the page is reported, not read
    pdf = pymupdf.open()
    page = pdf.new_page()
    readable = ["Widget Works Inc. (synthetic)", "Model 9 unit"]
    shifted = [_shift(t) for t in ["Total price for the equipment", "Requested delivery address",
                                   "Approved and released for production", "Contact person for deliveries"]]
    for i, t in enumerate(readable + shifted + [_shift("Total price") + " $ 99,999.00"]):
        page.insert_text((50, 60 + 18 * i), t, fontsize=10)
    path = tmp_path / "garbled_SYNTHETIC.pdf"
    pdf.save(path)
    doc = parse_pdf(path)
    assert doc.garbled_pages == [1]
    assert 1 in doc.unreadable_pages
    assert all(f["reason"] != "garbled_text" for f in doc.suspicious)   # not an attack: not in the hidden-text list
    vb = extract_bid(doc, None)
    assert vb.quoted_total is None


# ---------------------------------------------------------------- table borders are not a cover
def _page_with_text_then(draw) -> pymupdf.Page:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((60, 100), "LEAD TIME 4-6 WEEKS  Total $1,000.00", fontsize=11)
    shape = page.new_shape()
    draw(shape)
    shape.finish(fill=(0, 0, 0), color=None)
    shape.commit()
    return page


def test_thin_table_borders_drawn_after_text_do_not_hide_it() -> None:
    from app.trust.hidden_text import find_hidden_text

    def borders(shape) -> None:             # one filled path of 0.5 pt cell borders whose bounding box spans the row
        for x in (50, 150, 300, 450):
            shape.draw_rect(pymupdf.Rect(x, 80, x + 0.5, 110))
    assert find_hidden_text(_page_with_text_then(borders), 1) == []


def test_an_opaque_box_drawn_over_text_still_hides_it() -> None:
    from app.trust.hidden_text import find_hidden_text
    hits = find_hidden_text(_page_with_text_then(lambda s: s.draw_rect(pymupdf.Rect(50, 80, 450, 110))), 1)
    assert hits and all(h["reason"] == "covered_by_shape" for h in hits)


# ---------------------------------------------------------------- totals and exclusions on US quotes
def test_total_each_times_quantity_is_the_extended_total() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Unit A List price $50,000.00 Program price $40,000.00",
                           "Sub Total $40,000.00", "Total $43,000.00 each X3 = $129,000.00"]), None)
    assert vb.quoted_total == 129000.0 and vb.total_labelled is True


@pytest.mark.parametrize("line", ["Estimated Freight Charge: $90 each, Example TX to AK",
                                  "Minimum Billing: A minimum billing of not less than $60 will apply"])
def test_freight_or_minimum_billing_alone_is_not_the_bid_total(line: str) -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Unit model X1", line]), None)
    assert vb.quoted_total is None


def test_taxes_in_an_exclusions_list_are_excluded() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total $10,000.00", "This Quote Specifically Excludes:",
                           "Installation", "Any applicable Taxes", "Crane or Rigging at Job Site"]), None)
    assert vb.taxes_extra is not None and vb.taxes_extra.text == "Any applicable Taxes"


def test_lettered_exclusions_list() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total $10,000.00", "EXCLUSIONS", "A.", "Permit fees", "B.",
                           "Tax", "Start-up – INCLUDED IN PRICING ABOVE"]), None)
    assert vb.taxes_extra is not None and vb.taxes_extra.text == "Tax"


def test_does_not_include_any_tax() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total $10,000.00", "Quote value does not include any tax."]), None)
    assert vb.taxes_extra is not None


def test_items_after_an_inclusions_heading_are_not_exclusions() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total $10,000.00", "EXCLUSIONS", "Permit fees",
                           "Price includes the following:", "Sales tax"]), None)
    assert vb.taxes_extra is None


def test_repeated_document_title_is_not_a_supplier() -> None:
    doc = _doc(["Detail Bill of Material", "Project Name:", "Example - IFS"],
               ["Detail Bill of Material", "Project Name:", "Example - IFS"])
    assert vendor_name(doc) == doc.filename


def test_garbled_page_is_read_by_ocr_when_an_engine_is_available(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.parsing.ocr.available", lambda: True)
    monkeypatch.setattr("app.parsing.pdf.ocr_page", lambda page: [("Total price $1,000.00", (50, 60, 300, 72), 91.0)])
    pdf = pymupdf.open()
    page = pdf.new_page()
    for i, t in enumerate(["Total price for the equipment", "Requested delivery address", "Approved for production"]):
        page.insert_text((50, 60 + 18 * i), _shift(t), fontsize=10)
    path = tmp_path / "garbled_ocr_SYNTHETIC.pdf"
    pdf.save(path)
    doc = parse_pdf(path)
    assert doc.garbled_pages == [1] and doc.ocr_pages == [1] and 1 not in doc.unreadable_pages
    assert extract_bid(doc, None).quoted_total == 1000.0


# ---------------------------------------------------------------- '$' only: read as USD, never silently
def _dollar_bid(name: str, amount: int) -> ParsedDocument:
    lines = [f"Quotation - {name}", f"Total: ${amount:,}.00",
             "Freight, site testing, commissioning, spares and factory acceptance test: included"]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64],
                          [Page(1, [Line(1, i + 1, t, (50.0, 40.0 + 14 * i, 400.0, 52.0 + 14 * i)) for i, t in enumerate(lines)])])


def _run(currency: str, confirmed: set[str] | None = None) -> dict:
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    fx = {"USD": {"rate": 83.0, "as_of": "2026-01-01", "source": "test"}}
    res = BidLevelingAgent().run([_dollar_bid("Alpha", 50_000), _dollar_bid("Beta", 52_000)], currency=currency,
                                 fx_rates=fx, allowances={}, confirmed_currency_vendors=confirmed or set())
    return {v["vendor"]: v for v in res.result["vendors"]}


def test_dollar_bids_in_a_usd_project_are_ranked_with_a_review_note() -> None:
    by = _run("USD")
    assert all(v["status"] == "comparable" for v in by.values())
    assert all("DOLLAR_READ_AS_USD" in v["review"] for v in by.values())


def test_dollar_bids_in_another_currency_wait_for_confirmation() -> None:
    by = _run("INR")
    assert all(v["status"] == "not_comparable" and "CURRENCY_ASSUMED" in v["block_reasons"] for v in by.values())
    confirmed = _run("INR", {"Alpha", "Beta"})
    assert all(v["status"] == "comparable" for v in confirmed.values())


@pytest.mark.parametrize("text", ["Kestrel Transformers, PO Box 535 Example UT 84000", "Our engineers, 24 hours a day",
                                  "Distributors,1200 units"])
def test_rs_inside_a_word_is_not_a_rupee_sign(text: str) -> None:
    from app.rules.leveling_rules import detect_currencies
    assert priced_amounts(text) == [] and detect_currencies(text) == set()


def test_conflicts_reach_the_leveling_result() -> None:
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    a = ParsedDocument("a.pdf", "a" * 64, [Page(1, [Line(1, i + 1, t, (50.0, 40.0 + 14 * i, 400.0, 52.0 + 14 * i)) for i, t in
                                                    enumerate(["Quotation - Alpha", "Total: USD 50,000", "Quote Validity: 30 Days",
                                                               "Pricing is good for 10 days."])])])
    b = ParsedDocument("b.pdf", "b" * 64, [Page(1, [Line(1, 1, "Quotation - Beta", (50.0, 40.0, 400.0, 52.0)),
                                                    Line(1, 2, "Total: USD 52,000", (50.0, 54.0, 400.0, 66.0))])])
    res = BidLevelingAgent().run([a, b], currency="USD", allowances={})
    alpha = next(v for v in res.result["vendors"] if v["vendor"] == "Alpha")
    assert alpha["validity_conflict"] is True and "VALIDITY_CONFLICT" in alpha["review"]


# ---------------------------------------------------------------- follow-up fixes (second pass on the real misses)
def test_separately_priced_packages_use_the_first_and_list_the_rest() -> None:
    doc = _doc(["Widget Works Inc. (synthetic)", "QTY", "SITE ONE", "TOTAL PRICE", "Unit model A 100 kW package", "$70,000.00"],
               ["QTY", "SITE TWO", "TOTAL PRICE", "Unit model B 150 kW package", "$95,000.00"])
    vb = extract_bid(doc, None)
    assert vb.quoted_total == 70000.0 and vb.several_packages is True
    assert [ln.text for ln in vb.alternates] == ["$95,000.00"]


def test_freight_allowed_beats_a_generic_terms_clause() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total: $10,000.00",
                           "Standard freight allowed to the site (Off-loading by others)"],
                          ["General terms", "transportation charges paid by buyer unless stated otherwise"]), None)
    assert {e.kind for e in vb.scope["freight"]} == {"incl"}


def test_freight_charged_with_an_amount_still_counts() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total: $10,000.00", "Freight allowed to the dock",
                           "Crane freight to site charged separately: $900.00"]), None)
    assert any(e.kind == "excl" and e.amount == 900.0 for e in vb.scope["freight"])


def test_a_quote_for_several_sizes_has_no_single_rating() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Padmount 300 KVA unit", "Padmount 500 KVA unit",
                           "Padmount 750 KVA unit", "Estimated Total: $500,000.00"]), None)
    assert vb.rating is None


def test_one_size_quoted_twice_keeps_its_rating() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "New 350 KW set", "350 kW W/Fan 480 VOLT", "Total: $100,000.00",
                           "Other models: 500 kW available"]), None)
    assert vb.rating == (350.0, "kW")


def test_a_total_restating_one_part_is_not_a_mismatch() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "1 Pad Mounted Transformer $ 136,000.00 $ 136,000.00",
                           "Sub Total USD $ 136,000.00", "Quote Total USD $ 136,000.00"]), None)
    assert vb.quoted_total == 136000.0 and vb.total_mismatch is False


def test_freight_invoiced_and_prepaid_fob_factory_is_charged_freight() -> None:
    vb = extract_bid(_doc(["Widget Works Inc. (synthetic)", "Total: $10,000.00", "Freight invoiced",
                           "Freight: $700.00 (No Mark Up Passed Through)",
                           "FREIGHT - Equipment is delivered F.O.B. Factory. Freight is prepaid to first customer destination"]), None)
    kinds = [(e.kind, e.amount) for e in vb.scope["freight"]]
    assert ("excl", 700.0) in kinds and all(k == "excl" for k, _ in kinds)
