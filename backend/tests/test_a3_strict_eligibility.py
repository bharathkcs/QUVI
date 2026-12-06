"""A3 ranking eligibility is strict: an assumed currency, an unconvertible currency or an unusable FX rate is never ranked."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from app.agents.a3_bid_leveling.agent import BidLevelingAgent, _usable_fx
from app.parsing.pdf import Line, Page, ParsedDocument


def _doc(name: str, lines: list[str]) -> ParsedDocument:
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i)) for i, t in enumerate(lines)]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64], [Page(1, ls)])


_SCOPE_INCLUDED = ["Freight to site is included in our price.", "Site testing and commissioning is included in our price.",
                   "FAT is included in our price.", "Spares are included in our price."]


def _bid(name: str, header: str, amount: str) -> ParsedDocument:
    return _doc(name, [f"Quotation - {name} (SYNTHETIC)", header, "Total (ex-GST)", amount, *_SCOPE_INCLUDED])


def _vendors(res) -> dict:
    return {v["vendor"].split(" (")[0]: v for v in res.result["vendors"]}


def test_assumed_currency_is_not_ranked_until_confirmed():
    bids = [_bid("Alpha", "Price schedule - INR", "10,000,000"), _bid("Beta", "Prices", "9,000,000")]
    v = _vendors(BidLevelingAgent().run(bids))
    assert v["Beta"]["status"] == "not_comparable" and "CURRENCY_ASSUMED" in v["Beta"]["block_reasons"]
    assert v["Beta"]["leveled_total"] is None
    confirmed = _vendors(BidLevelingAgent().run(bids, confirmed_currency_vendors={"Beta (SYNTHETIC)"}))
    assert confirmed["Beta"]["status"] == "comparable"


def test_foreign_currency_without_fx_rate_is_not_ranked():
    bids = [_bid("Alpha", "Price schedule - INR", "10,000,000"), _bid("Gamma", "Price schedule - EUR", "EUR 90,000")]
    res = BidLevelingAgent().run(bids, fx_rates={})
    g = _vendors(res)["Gamma"]
    assert g["status"] == "not_comparable" and g["leveled_total"] is None
    assert (res.result["recommended"] or {}).get("vendor") != "Gamma"


def test_undated_or_nonpositive_fx_rate_is_rejected():
    bids = [_bid("Alpha", "Price schedule - INR", "10,000,000"), _bid("Gamma", "Price schedule - EUR", "EUR 90,000")]
    for bad in ({"rate": 90.0}, {"rate": 0, "as_of": "2026-01-01"}, {"rate": float("nan"), "as_of": "2026-01-01"}):
        g = _vendors(BidLevelingAgent().run(bids, fx_rates={"EUR": bad}))["Gamma"]
        assert g["status"] == "not_comparable" and g["leveled_total"] is None


@settings(max_examples=100, deadline=None)
@given(st.one_of(st.none(), st.text(max_size=5), st.floats(allow_nan=True, allow_infinity=True)),
       st.one_of(st.none(), st.just(""), st.just("None"), st.just("2026-01-01")))
def test_fx_rate_usable_only_when_finite_positive_and_dated(rate, as_of):
    ok = _usable_fx({"rate": rate, "as_of": as_of})
    if ok:
        assert float(rate) > 0 and float(rate) < float("inf") and as_of == "2026-01-01"


@settings(max_examples=40, deadline=None)
@given(st.integers(1_000_000, 90_000_000), st.integers(1_000_000, 90_000_000),
       st.sampled_from(["Prices", "Rates"]), st.sampled_from(["", "EUR "]))
def test_no_ranked_vendor_has_assumed_currency_or_missing_fx(a, b, header, prefix):
    bids = [_bid("Alpha", "Price schedule - INR", f"{a:,}"), _bid("Beta", header, f"{prefix}{b:,}")]
    for v in BidLevelingAgent().run(bids, fx_rates={}).result["vendors"]:
        if v["status"] == "comparable":
            assert v["leveled_total"] is not None and not v["unpriced_scope"]
            assert "CURRENCY_ASSUMED" not in v["review"] and v["quoted_currency"] == "INR"
