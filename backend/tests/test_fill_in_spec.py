"""Specs written as a numbered fill-in form (real bid packets, e.g. a city IFB): the Submittal check reads their items
as requirements instead of finding none. Synthetic text only."""
from __future__ import annotations

from app.agents.a4_submittal.agent import SubmittalAgent, extract_requirements
from app.agents.a4_submittal.fill_in_form import form_items
from app.parsing.pdf import Line, Page, ParsedDocument

HEADER = "IFB 99-001 | Example Standby Generator | Issue Date: 01/02/2031"


def _page(no: int, texts: list[str]) -> Page:
    return Page(no, [Line(no, i + 1, t, (40.0, 40.0 + 12 * i, 400.0, 51.0 + 12 * i)) for i, t in enumerate(texts)])


SPEC = ParsedDocument("ifb_SYNTHETIC.pdf", "c" * 64, [
    _page(1, [HEADER, "1. Overview and Goals", "The City intends to award a one-year contract."]),
    _page(2, [HEADER, "1. Example X200, 200kW, 277/480", "_1______________", "Volt, 3-phase standby", "2______________",
              "2. Meets NFPA 110 and UL2200 listed", "_2______________", "ENGINE", "Describe:_ ________",
              "1. Diesel fueled engine", "_1______________", "2. Electronic governor", "_2______________",
              "CONTROL PANEL", "1. Alarm horn indicates shutdown", "_1______________", "a.", "System shutdown (red)",
              "_1a_____________", "Page Footer Rev 1"]),
    _page(3, [HEADER, "FUEL TANK", "1. Sub-base fuel tank, minimum 24 hours runtime", "_1______________",
              "2. Tank capacity minimum 300 gal", "_2______________", "_3______________", "Page Footer Rev 1"]),
])


def test_items_are_read_with_section_codes_and_wrapped_text() -> None:
    items = {c: t for c, t, _ in form_items(SPEC)}
    assert items["General 1"] == "Example X200, 200kW, 277/480 Volt, 3-phase standby"
    assert items["Engine 2"] == "Electronic governor"
    assert items["Control Panel 1a"] == "System shutdown (red)"
    assert "Overview and Goals" not in " ".join(items.values())       # page without answer blanks: instructions, skipped
    assert not any("IFB 99-001" in t or "Footer" in t for t in items.values())   # running header / footer


def test_requirements_include_the_rating_as_a_minimum() -> None:
    reqs, _scope = extract_requirements(SPEC)
    by = {r.code: r for r in reqs}
    rating = by["General 1"]
    assert rating.operator == "min" and rating.value == "200" and rating.unit.lower() == "kw"
    assert by["Fuel Tank 1"].operator == "min" and by["Fuel Tank 1"].value == "24"
    assert len(reqs) >= 7 and all(r.line is not None for r in reqs)


def test_a_smaller_unit_is_a_deviation() -> None:
    sub = ParsedDocument("quote_SYNTHETIC.pdf", "d" * 64, [_page(1, ["Quotation - Example Power (synthetic)",
                                                                       "Rated output: 40 kW standby", "Total $20,000.00"])])
    env = SubmittalAgent().run(SPEC, sub, item_code="GEN-01", category="generator")
    assert env.status != "insufficient_data"
    rows = {r["req_code"]: r for r in env.result.get("requirements", env.result.get("checks", []))}
    assert rows["General 1"]["verdict"].lower().startswith("dev") or rows["General 1"]["verdict"] in ("deviates", "DEVIATES")


def test_a_number_cited_from_a_value_with_its_unit_attached() -> None:
    from app.trust.text import token_in
    assert token_in("200", "Example X200, 200kW, 277/480")
    assert not token_in("200", "Example X200 only")            # never inside another token
    assert not token_in("20", "rated 200kW")
    assert not token_in("kW", "rated 200kWh")                   # words keep the strict edge
