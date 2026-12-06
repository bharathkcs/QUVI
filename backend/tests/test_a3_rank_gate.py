"""A3 final ranking gate: no vendor is ranked with an unpriced scope gap, an unconvertible currency or an assumed
currency the buyer has not confirmed - whatever path produced it (rules, LLM merge, peer pricing). Synthetic data only."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from app.agents.a3_bid_leveling.agent import BidLevelingAgent, enforce_rank_eligibility, rank_blockers
from app.agents.a3_bid_leveling.extract import VendorBid
from app.agents.a3_bid_leveling.llm_path import _merge_bid
from app.parsing.pdf import Line, Page, ParsedDocument

FX = {"USD": {"rate": 83.0, "as_of": "2026-01-01", "source": "test"}}


def _doc(name: str, lines: list[str]) -> ParsedDocument:
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i)) for i, t in enumerate(lines)]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64], [Page(1, ls)])


def _vendors(res) -> dict:
    return {v["vendor"]: v for v in res.result["vendors"]}


def _assert_gate(res, confirmed: frozenset = frozenset()) -> None:
    """Every comparable vendor, and the recommendation, passes the strict gate."""
    by = _vendors(res)
    for v in by.values():
        if v["status"] == "comparable":
            assert rank_blockers(v, res.result["currency"], set(confirmed)) == [], v["vendor"]
    rec = (res.result.get("recommended") or {}).get("vendor")
    if rec is not None:
        assert by[rec]["status"] == "comparable"


# ------------------------------------------------------------------ unit: the gate itself
_adder = st.fixed_dictionaries({"scope": st.sampled_from(["Freight to site", "Spares"]),
                                "amount": st.one_of(st.none(), st.floats(0, 1e6, allow_nan=False))})
_vendor = st.fixed_dictionaries({
    "vendor": st.sampled_from(["A", "B", "C", "D"]),
    "status": st.just("comparable"),
    "leveled_total": st.one_of(st.none(), st.floats(1, 1e9, allow_nan=False), st.just(float("nan")), st.just(float("inf"))),
    "quoted_currency": st.sampled_from([None, "INR", "USD", "EUR"]),
    "fx": st.one_of(st.none(), st.just({"currency": "USD", "rate": 83.0, "as_of": "2026-01-01"}),
                    st.just({"currency": "USD", "rate": 83.0, "as_of": None})),
    "adders": st.lists(_adder, max_size=3),
    "unpriced_scope": st.lists(st.just("Spares"), max_size=1),
    "review": st.lists(st.sampled_from(["CURRENCY_ASSUMED", "TOTAL_UNVERIFIED"]), max_size=2, unique=True),
    "block_reasons": st.just([]),
})


@settings(max_examples=300, deadline=None)
@given(st.lists(_vendor, min_size=1, max_size=5), st.sets(st.sampled_from(["A", "B", "C", "D"])))
def test_gate_leaves_no_comparable_vendor_with_a_blocker(vendors, confirmed):
    warnings, clar = [], []
    enforce_rank_eligibility(vendors, "INR", confirmed, warnings, clar)
    for v in vendors:
        if v["status"] == "comparable":
            assert rank_blockers(v, "INR", confirmed) == []
            assert all(a["amount"] is not None for a in v["adders"]) and not v["unpriced_scope"]
            assert v["quoted_currency"] in (None, "INR") or (v["fx"] and v["fx"]["as_of"])
            assert "CURRENCY_ASSUMED" not in v["review"] or v["vendor"] in confirmed
        else:
            assert v["leveled_total"] is None and "NOT_COMPARABLE_WITHOUT_CLARIFICATION" in v["block_reasons"]
    assert len(clar) == sum(v["status"] != "comparable" for v in vendors)


def test_fx_record_for_another_currency_does_not_make_a_bid_rankable():
    v = {"vendor": "A", "status": "comparable", "leveled_total": 1e6, "quoted_currency": "EUR", "adders": [], "review": [],
         "fx": {"currency": "USD", "rate": 83.0, "as_of": "2026-01-01"}, "unpriced_scope": [], "block_reasons": []}
    assert rank_blockers(v, "INR", set()) == ["CURRENCY_MISMATCH"]


# ------------------------------------------------------------------ end to end: random bids through the agent
_SPARES = ["Spares: included", "Spares: excluded", "Spares: excluded, charged separately INR 50,000", None]


def _bid(name: str, kind: str, amount: int, spares: str | None) -> ParsedDocument:
    total = {"inr": ("Price schedule - INR", f"Total (ex-GST): INR {amount:,}"),
             "bare": ("Prices", f"Total (ex-GST) {amount:,}"),
             "usd": ("Price schedule - USD", f"Total (ex-GST): USD {amount // 80:,}"),
             "eur": ("Price schedule - EUR", f"Total (ex-GST): EUR {amount // 90:,}")}[kind]
    lines = [f"Quotation - {name}", *total, "Freight, site testing, commissioning and factory acceptance test: included"] + (
        [spares] if spares else []
    )
    return _doc(name, lines)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from(["inr", "bare", "usd", "eur"]), st.integers(2_000_000, 9_000_000), st.sampled_from(_SPARES)), min_size=2, max_size=4
    ),
    st.booleans(),
    st.data(),
)
def test_agent_never_ranks_unpriced_or_unconvertible_or_assumed(specs, with_fx, data):
    names = ["Alpha", "Beta", "Gamma", "Delta"][: len(specs)]
    bids = [_bid(n, k, a, s) for n, (k, a, s) in zip(names, specs, strict=False)]
    confirmed = frozenset(data.draw(st.sets(st.sampled_from(names))))
    res = BidLevelingAgent().run(bids, fx_rates=FX if with_fx else {}, allowances={}, confirmed_currency_vendors=set(confirmed))
    _assert_gate(res, confirmed)
    by = _vendors(res)
    for n, (k, _, _) in zip(names, specs, strict=False):
        if k == "eur" or (k == "usd" and not with_fx) or (k == "bare" and n not in confirmed):
            assert by[n]["status"] != "comparable", (n, k)


# ------------------------------------------------------------------ specific paths
def test_assumed_currency_peer_never_prices_another_vendors_gap():
    bids = [
        _bid("Alpha", "inr", 5_000_000, "Spares: excluded"),
        _bid("Beta", "inr", 5_100_000, "Spares: excluded, charged separately INR 50,000"),
        _bid("Gamma", "bare", 5_200_000, "Spares: excluded, charged separately INR 60,000"),
    ]
    by = _vendors(BidLevelingAgent().run(bids, allowances={}))
    assert by["Alpha"]["status"] == "not_comparable" and by["Alpha"]["leveled_total"] is None
    assert "Operational spares (2 years)" in by["Alpha"]["unpriced_scope"]
    # once Gamma's currency is confirmed it is a valid second peer and Alpha's gap is peer-priced
    by2 = _vendors(BidLevelingAgent().run(bids, allowances={}, confirmed_currency_vendors={"Gamma"}))
    assert by2["Alpha"]["status"] == "comparable"


def test_model_only_total_is_currency_assumed_unless_one_currency_is_printed():
    det = VendorBid(_doc("A", ["Quotation - A"]), "A")  # rules found no total, no currency
    llm = VendorBid(det.doc, "A", quoted_total=1_000_000.0)
    merged = _merge_bid(llm, det, [])
    assert merged.currency_assumed is True and merged.total_currency == "INR"
    det2 = VendorBid(det.doc, "A", currencies={"USD"})
    merged2 = _merge_bid(VendorBid(det.doc, "A", quoted_total=12_000.0), det2, [])
    assert merged2.currency_assumed is False and merged2.total_currency == "USD"


def test_rules_currency_assumed_survives_the_llm_merge():
    det = VendorBid(_doc("A", ["Quotation - A"]), "A", quoted_total=1_000_000.0, currency_assumed=True)
    merged = _merge_bid(VendorBid(det.doc, "A", quoted_total=1_000_000.0), det, [])
    assert merged.currency_assumed is True
