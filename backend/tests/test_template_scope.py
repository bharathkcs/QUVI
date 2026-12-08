"""With the AI off, a category's own scope lines (generator: ATS, enclosure, fuel tank, installation; transformer: oil fill,
routine tests) are read by rules, so the comparison still works. Synthetic bids only."""
from __future__ import annotations

from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.agents.a3_bid_leveling.extract import extract_bid
from app.agents.a3_bid_leveling.template_scope import add_template_scope, keyword_pattern
from app.parsing.pdf import Line, Page, ParsedDocument
from app.config import scope_template


def _doc(name: str, lines: list[str]) -> ParsedDocument:
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i)) for i, t in enumerate(lines)]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64], [Page(1, ls)])


def _scope(lines: list[str], category: str) -> dict[str, list[tuple[str, float | None]]]:
    vb = extract_bid(_doc("Alpha", lines), 24)
    add_template_scope(vb, scope_template(category)["scope_lines"], 24)
    return {k: [(e.kind, e.amount) for e in v] for k, v in vb.scope.items()}


def test_keywords_match_whole_words_with_simple_endings() -> None:
    rx = keyword_pattern(["install", "ats"])
    assert rx is not None
    assert rx.search("Installation on your pad") and rx.search("800 A ATS")
    assert not rx.search("Kolkata stats office")


def test_generator_items_stated_as_included_are_included() -> None:
    s = _scope(["Quotation - Alpha Gensets (SYNTHETIC)", "Total price for 500 kVA DG set: INR 48,50,000",
                "Price includes acoustic enclosure, 990 litre base fuel tank and AMF panel with 800 A ATS.",
                "Installation on your concrete pad is included."], "generator")
    for code in ("enclosure", "fuel_tank", "ats", "installation"):
        assert s[code][0][0] == "incl", code


def test_an_item_offered_at_extra_cost_is_excluded_with_its_price() -> None:
    s = _scope(["Quotation - Alpha Gensets (SYNTHETIC)", "Total price for 500 kVA DG set: INR 44,20,000",
                "Installation and exhaust piping are not in our scope; can be offered at Rs 1,60,000."], "generator")
    assert s["installation"] == [("excl", 160000.0)]


def test_a_wrapped_inclusive_sentence_is_read_as_one() -> None:
    s = _scope(["Proposal - Alpha Transformers (SYNTHETIC)",
                "Total lump sum price for 1000 kVA transformer, FOR site, inclusive of freight, transit insurance,",
                "first oil fill, witnessed routine tests, site testing and commissioning:", "INR 15,20,000"], "transformer")
    assert s["oil"][0][0] == "incl" and s["fat"][0][0] == "incl"


def test_an_item_never_mentioned_stays_unknown() -> None:
    s = _scope(["Quotation - Alpha Gensets (SYNTHETIC)", "Total price for 500 kVA DG set: INR 48,50,000"], "generator")
    assert "fuel_tank" not in s


def test_generator_bids_compare_with_the_ai_off() -> None:
    full = ["Total price for 500 kVA diesel generator set: INR 48,50,000",
            "Price includes acoustic enclosure, 990 litre base fuel tank and AMF panel with 800 A ATS.",
            "Price is inclusive of freight up to site.", "Installation on your concrete pad is included.",
            "Start-up, load bank test and commissioning included."]
    bids = [_doc("Alpha", ["Quotation - Alpha Gensets (SYNTHETIC)", *full]),
            _doc("Beta", ["Quotation - Beta Power (SYNTHETIC)", *[f.replace("48,50,000", "47,00,000") for f in full]])]
    res = BidLevelingAgent().run(bids, category="generator", currency="INR", confirmed_currency_vendors={"Alpha Gensets (SYNTHETIC)",
                                                                                                         "Beta Power (SYNTHETIC)"})
    status = {v["vendor"]: v["status"] for v in res.result["vendors"]}
    assert set(status.values()) == {"comparable"}, status
