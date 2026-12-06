"""Hypothesis properties for A3 ranking (BR-21 as amended by ADR-0007)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from app.rules.leveling_rules import rank_vendors

_vendor = st.fixed_dictionaries({
    "leveled_total": st.integers(1_000_000, 900_000_000).map(float),
    "delivery_weeks": st.one_of(st.none(), st.integers(1, 60)),
    "validity_days": st.one_of(st.none(), st.integers(0, 180)),
    "eligible": st.booleans(),
})
_vendors = st.lists(_vendor, min_size=1, max_size=7).map(
    lambda vs: [{**v, "name": f"V{i}"} for i, v in enumerate(vs)])


@settings(max_examples=150, deadline=None)
@given(_vendors, st.booleans(), st.permutations(range(7)))
def test_ranking_is_invariant_to_vendor_order(vendors, critical, perm):
    order = [i for i in perm if i < len(vendors)]
    a = [v["name"] for v in rank_vendors(vendors, critical_path=critical)]
    b = [v["name"] for v in rank_vendors([vendors[i] for i in order], critical_path=critical)]
    assert a == b


@settings(max_examples=150, deadline=None)
@given(_vendors, st.booleans())
def test_winner_is_never_ineligible_and_ranking_is_complete(vendors, critical):
    ranked = rank_vendors(vendors, critical_path=critical)
    elig = {v["name"] for v in vendors if v["eligible"]}
    assert {v["name"] for v in ranked} == elig


@settings(max_examples=150, deadline=None)
@given(_vendors)
def test_winner_is_cheapest_unless_inside_tie_band(vendors):
    ranked = rank_vendors(vendors, tie_band_pct=1.0, critical_path=True)
    if not ranked:
        return
    best = min(v["leveled_total"] for v in vendors if v["eligible"])
    assert ranked[0]["leveled_total"] <= best * 1.01


@settings(max_examples=150, deadline=None)
@given(_vendors, st.integers(1, 50))
def test_ranking_monotonic_in_price_without_delivery_pressure(vendors, idx):
    """With delivery not mattering, lowering a vendor's price never makes it rank worse."""
    elig = [v for v in vendors if v["eligible"]]
    if not elig:
        return
    target = elig[idx % len(elig)]
    before = [v["name"] for v in rank_vendors(vendors)].index(target["name"])
    cheaper = [{**v, "leveled_total": v["leveled_total"] * 0.9} if v is target else v for v in vendors]
    after = [v["name"] for v in rank_vendors(cheaper)].index(target["name"])
    assert after <= before


def test_unpriced_bid_is_never_ranked():
    vendors = [{"name": "A", "leveled_total": None, "delivery_weeks": 4, "validity_days": 90, "eligible": True},
               {"name": "B", "leveled_total": 5e6, "delivery_weeks": 9, "validity_days": 90, "eligible": True}]
    assert [v["name"] for v in rank_vendors(vendors)] == ["B"]
