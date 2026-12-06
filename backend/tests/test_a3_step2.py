"""IMPROVEMENT_PLAN Step 2 (A3-05..A3-14, X-07) and the ten A3 acceptance scenarios (plan section 4).

Every bid is a synthetic one-page PDF built here from `tests/fixtures/leveling/*.json` (all _SYNTHETIC).
LLM_MODE is off (conftest); nothing here calls a model."""
import json
from pathlib import Path

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.parsing.pdf import Line, Page, ParsedDocument
from app.rules.leveling_rules import EXCLUSION, INCLUSION, classify_clause, is_grand_total, is_total_line
from app.trust.citations import source_for_line
from tests.test_a3_build import bid

FIX = Path(__file__).parent / "fixtures" / "leveling"
FULL = ["Freight to site is included in our price.", "Site testing and commissioning is included in our price.",
        "FAT is included in our price.", "Spares are included in our price."]


def fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def docs_for(tmp_path, fx):
    return [bid(tmp_path, k, lines) for k, lines in fx["bids"].items()]


def run(docs, **kw):
    return BidLevelingAgent().run(list(docs), package_code="T-2", **kw)


def vend(env, key):
    return next(v for v in env.result["vendors"] if v["vendor"].startswith(f"Vendor {key} "))


def rec_key(env):
    rec = env.result["recommended"]
    return rec["vendor"].split()[1] if rec else None


def test_fixtures_are_marked_synthetic():
    for p in FIX.glob("*.json"):
        assert json.loads(p.read_text(encoding="utf-8"))["_SYNTHETIC"] is True, p.name


# ======================================================================= first-run root causes (general fixes)
def test_witness_by_the_purchaser_is_not_an_exclusion():
    assert classify_clause("FAT, with witness by the purchaser, is part of this offer.").clause_type == INCLUSION
    assert classify_clause("FAT witnessed by the client is included.").clause_type == INCLUSION
    assert classify_clause("Unloading at site by the purchaser.").clause_type == EXCLUSION        # still an exclusion


def test_at_no_extra_cost_is_an_inclusion():
    assert classify_clause("Mandatory spares are supplied with the equipment at no extra cost.").clause_type == INCLUSION
    assert classify_clause("Spares are provided without any additional charge.").clause_type == INCLUSION
    assert classify_clause("Spares will be charged extra.").clause_type == EXCLUSION              # still an exclusion


def test_delivery_from_receipt_of_advance_is_delivery_not_payment(tmp_path):
    assert classify_clause("Delivery: 18 weeks from receipt of advance.").category == "delivery"
    assert classify_clause("Payment: 30% advance with PO.").category == "payment_terms"
    env = run([bid(tmp_path, "A", FULL + ["Delivery: 18 weeks from receipt of advance.", "Total: INR 4,00,00,000"])])
    assert vend(env, "A")["delivery_weeks"] == 18
    assert "advance" not in env.result["recommended"]["reason"]


def test_silent_vendor_with_no_priced_peer_is_not_ranked(tmp_path):
    a = bid(tmp_path, "A", FULL[:1] + FULL[2:] + ["Total: INR 3,00,00,000"])        # silent on commissioning, cheapest
    b = bid(tmp_path, "B", FULL + ["Total: INR 3,50,00,000"])
    env = run([a, b])
    va = vend(env, "A")
    assert va["status"] == "not_comparable" and va["leveled_total"] is None
    assert "NOT_COMPARABLE_WITHOUT_CLARIFICATION" in va["block_reasons"]
    assert rec_key(env) == "B"
    assert any("commissioning" in q.lower() and "Vendor A" in q for q in env.result["clarification_drafts"])


def test_multilingual_total_labels_from_yaml():
    assert is_total_line("कुल योग: ₹ 4,00,00,000")
    assert is_total_line("மொத்தம்: ₹ 4,00,00,000")
    assert not is_total_line("उप-योग: ₹ 1,00,000")
    assert is_grand_total("सकल योग: ₹ 4,00,00,000")


def test_subtotal_plus_components_checked_against_total(tmp_path):
    ok = bid(tmp_path, "A", FULL + ["Sub-total for equipment supply: INR 3,00,00,000", "Packing and handling: INR 50,00,000",
                                    "Lump sum price: INR 3,50,00,000"])
    bad = bid(tmp_path, "B", FULL + ["Sub-total for equipment supply: INR 3,00,00,000", "Packing and handling: INR 50,00,000",
                                     "Lump sum price: INR 3,60,00,000"])
    env = run([ok, bad])
    assert vend(env, "A")["quoted_total"] == 35_000_000 and "TOTAL_MISMATCH" not in vend(env, "A")["review"]
    assert vend(env, "B")["quoted_total"] == 36_000_000 and "TOTAL_MISMATCH" in vend(env, "B")["review"]


# ======================================================================= acceptance scenario 1
def test_s1_peer_median_freight_plug_makes_cheapest_bid_lose(tmp_path):
    env = run(docs_for(tmp_path, fixture("s01_freight_peer_plug.json")))
    vb = vend(env, "B")
    plug = next(a for a in vb["adders"] if a["scope"] == "Freight to site")
    assert (plug["amount"], plug["basis"]) == (2_500_000, "peer_median")
    src = next(s for s in env.sources if s["id"] == plug["source_ids"][0])
    assert src["type"] == "computation" and src["computed"] is True and len(src["inputs"]) == 2
    assert vb["leveled_total"] == 37_800_000 + 2_500_000
    assert rec_key(env) == "A"
    steps = [w["step"] for w in vb["waterfall"]]
    assert steps[0] == "quoted_total" and "gap_plug" in steps and steps[-1] == "leveled_total"


# ======================================================================= acceptance scenario 2
def test_s2_unpriced_freight_no_peer_no_allowance_is_not_comparable(tmp_path):
    env = run(docs_for(tmp_path, fixture("s02_freight_no_peer.json")), allowances={})
    vb = vend(env, "B")
    assert vb["status"] == "not_comparable" and vb["leveled_total"] is None
    assert {"UNPRICED_SCOPE", "NOT_COMPARABLE_WITHOUT_CLARIFICATION"} <= set(vb["block_reasons"])
    assert rec_key(env) == "A"
    # the clarification draft exists (the outbox send itself is X-05, built separately)
    assert any(q.startswith(vb["vendor"]) and "freight" in q.lower() for q in env.result["clarification_drafts"])
    # X-07: at zero freight B would beat A, so the missing price can change the winner
    sens = next(s for s in env.result["sensitivity"] if s["vendor"] == vb["vendor"])
    assert sens["status"] == "DECISION_SENSITIVE" and "before award" in sens["message"]
    assert env.result["award_readiness"]["status"] == "NOT_READY"


def test_s2_missing_item_that_cannot_change_the_winner(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Total: INR 3,00,00,000"])
    b = bid(tmp_path, "B", ["Freight: not included."] + FULL[1:] + ["Total: INR 3,50,00,000"])
    env = run([a, b], allowances={})
    sens = next(s for s in env.result["sensitivity"] if s["vendor"] == vend(env, "B")["vendor"])
    assert sens["status"] == "NOT_SENSITIVE" and "cannot change the winner" in sens["message"]
    assert env.result["award_readiness"]["status"] != "NOT_READY"


def test_verified_allowance_is_ladder_step_3(tmp_path):
    fx = fixture("s02_freight_no_peer.json")
    allowances = {"freight": {"amount": 4_000_000, "as_of": "2026-11-01", "verified": True, "source": "synthetic estimate"}}
    env = run(docs_for(tmp_path, fx), allowances=allowances)
    vb = vend(env, "B")
    plug = next(a for a in vb["adders"] if a["scope"] == "Freight to site")
    assert (plug["amount"], plug["basis"]) == (4_000_000, "allowance")
    assert vb["status"] == "comparable" and vb["leveled_total"] == 41_800_000
    src = next(s for s in env.sources if s["id"] == plug["source_ids"][0])
    assert src["computed"] is True and "2026-11-01" in src["description"]


def test_unverified_allowance_is_never_a_plug(tmp_path):
    allowances = {"freight": {"amount": 4_000_000, "as_of": "2026-11-01", "verified": False}}
    env = run(docs_for(tmp_path, fixture("s02_freight_no_peer.json")), allowances=allowances)
    assert vend(env, "B")["status"] == "not_comparable"


def test_allowances_and_fx_config_files_are_dated_and_synthetic():
    from app.rules.leveling_commercial import load_allowances, load_fx_table
    from app.config import load_yaml
    for name in ("allowances.yaml", "fx_rates.yaml"):
        y = load_yaml(name)
        assert y["_SYNTHETIC"] is True and y.get("as_of")
    assert isinstance(load_allowances("switchgear"), dict)
    assert load_fx_table() == {}                        # shipped rates are not applied to bids unless enabled


# ======================================================================= acceptance scenario 3
def test_s3_bank_guarantee_is_never_the_total(tmp_path):
    env = run(docs_for(tmp_path, fixture("s03_bank_guarantee.json")))
    assert vend(env, "A")["quoted_total"] == 40_000_000
    assert rec_key(env) == "A"


# ======================================================================= acceptance scenario 4
def test_s4_alternate_listed_not_summed(tmp_path):
    env = run(docs_for(tmp_path, fixture("s04_alternate.json")))
    va = vend(env, "A")
    assert va["quoted_total"] == 41_000_000 and va["leveled_total"] == 41_000_000
    assert [a["amount"] for a in va["alternates"]] == [32_000_000]
    assert va["alternates"][0]["source_ids"]


# ======================================================================= acceptance scenario 5
def test_s5_usd_bid_without_fx_table_blocks_ranking(tmp_path):
    env = run(docs_for(tmp_path, fixture("s05_usd.json")), fx_rates={})
    va = vend(env, "A")
    assert va["status"] == "not_comparable" and "CURRENCY_MISMATCH" in va["block_reasons"]
    assert rec_key(env) == "B"


def test_s5_fx_table_converts_and_shows_rate_and_date(tmp_path):
    fx = fixture("s05_usd.json")
    env = run(docs_for(tmp_path, fx), fx_rates=fx["fx_rates"])
    va = vend(env, "A")
    assert va["status"] == "comparable"
    assert va["quoted_total"] == 450_000 and va["quoted_currency"] == "USD"
    assert va["fx"] == {"currency": "USD", "rate": 84.0, "as_of": "2026-11-30", "source": fx["fx_rates"]["USD"]["source"]}
    assert va["leveled_total"] == pytest.approx(450_000 * 84.0)
    assert any(w["step"] == "fx" for w in va["waterfall"])
    # mixed currencies inside one bid are never converted silently
    vm = vend(env, "M")
    assert vm["status"] == "not_comparable" and "CURRENCY_MISMATCH" in vm["block_reasons"]


# ======================================================================= acceptance scenario 6 (A3-05)
def test_s6_tax_basis_normalised_to_ex_gst_changes_the_winner(tmp_path):
    env = run(docs_for(tmp_path, fixture("s06_gst.json")))
    va, vb, vc = vend(env, "A"), vend(env, "B"), vend(env, "C")
    assert (va["tax_basis"], vb["tax_basis"], vc["tax_basis"]) == ("incl_gst", "excl_gst", "excl_gst")
    assert va["quoted_total"] == 46_000_000                                  # printed value kept
    assert va["leveled_total"] == pytest.approx(46_000_000 / 1.18, abs=1)
    assert vb["leveled_total"] == 40_000_000
    assert rec_key(env) == "A"                                               # cheapest once everything is ex-GST
    tax = next(w for w in va["waterfall"] if w["step"] == "tax")
    assert tax["amount"] < 0 and tax["computed"] is True


def test_s6_unknown_tax_basis_goes_to_review_with_sensitivity(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Total: INR 4,00,00,000 + GST 18%"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 4,30,00,000"])                 # basis not stated
    env = run([a, b])
    vb = vend(env, "B")
    assert vb["tax_basis"] == "unknown" and "TAX_BASIS_UNKNOWN" in vb["review"]
    sens = next(s for s in env.result["sensitivity"] if s["vendor"] == vb["vendor"] and s["item"] == "tax basis")
    assert sens["status"] == "DECISION_SENSITIVE"                           # 4.30 incl. GST = 3.64 ex-GST < 4.00
    assert env.result["award_readiness"]["status"] == "NOT_READY"


def test_no_bid_states_tax_basis_is_consistent_and_not_flagged(tmp_path):
    env = run([bid(tmp_path, "A", FULL + ["Total: INR 4,00,00,000"]), bid(tmp_path, "B", FULL + ["Total: INR 4,30,00,000"])])
    assert all("TAX_BASIS_UNKNOWN" not in v["review"] for v in env.result["vendors"])


def test_tax_basis_detection():
    from app.rules.leveling_commercial import detect_tax_basis
    assert detect_tax_basis("Total Bid Price: INR 4.6 Cr (inclusive of GST at 18%)") == ("incl_gst", 0.18)
    assert detect_tax_basis("The price quoted is inclusive of GST at 12%.") == ("incl_gst", 0.12)
    assert detect_tax_basis("Total: INR 4,00,00,000 + GST 18%") == ("excl_gst", 0.18)
    assert detect_tax_basis("GST at 18% will be charged extra on the total.") == ("excl_gst", 0.18)
    assert detect_tax_basis("Prices are exclusive of taxes.") == ("excl_gst", None)
    assert detect_tax_basis("GSTIN: 33XXXXX0000X1Z0") == (None, None)
    assert detect_tax_basis("Freight to site is included in our price.") == (None, None)


# ======================================================================= acceptance scenario 7 (A3-06)
def test_s7_quantity_mismatch_flagged_and_normalised(tmp_path):
    fx = fixture("s07_qty.json")
    env = run(docs_for(tmp_path, fx), boq=fx["boq"])
    vb = vend(env, "B")
    flags = {a["flag"] for a in vb["anomalies"]}
    assert "quantity_mismatch" in flags
    qty = next(w for w in vb["waterfall"] if w["step"] == "qty")
    assert qty["amount"] == 2 * 2_500_000                                    # 2 missing panels at the vendor's unit price
    assert vb["leveled_total"] == 21_200_000 + 5_000_000
    assert rec_key(env) == "A"
    # 1.2 km vs 1200 m converts with pint: no flag on the cable line
    assert not any(a["flag"] == "quantity_mismatch" and "cable" in a["scope"].lower() for a in vb["anomalies"])
    vc = vend(env, "C")
    assert any(a["flag"] == "unit_not_convertible" for a in vc["anomalies"]) and "UNIT_NOT_CONVERTIBLE" in vc["review"]


def test_boq_line_parser_and_qty_check():
    from app.rules.leveling_commercial import parse_boq_line, qty_check
    ln = parse_boq_line("Item 1: VCB panel 12 kV, 8 nos @ INR 25,00,000 = INR 2,00,00,000")
    assert (ln.item_no, ln.qty, ln.unit, ln.rate, ln.amount) == (1, 8.0, "nos", 2_500_000, 20_000_000)
    assert "VCB panel" in ln.description
    assert parse_boq_line("Freight to site is included in our price.") is None
    assert qty_check(8, "nos", 10, "no.") == ("mismatch", 10.0)
    assert qty_check(1.2, "km", 1200, "m") == ("ok", 1.2)
    assert qty_check(1, "lot", 1200, "m")[0] == "not_convertible"


# ======================================================================= A3-07 anomalies are wired
def test_line_anomalies_arithmetic_duplicate_and_peer_median(tmp_path):
    items = ["Item 1: VCB panel, 10 nos @ INR 25,00,000 = INR 2,50,00,000", "Item 2: Relay panel, 2 nos @ INR 5,00,000 = INR 10,00,000"]
    a = bid(tmp_path, "A", FULL + items + ["Total: INR 2,60,00,000"])
    b = bid(tmp_path, "B", FULL + ["Item 1: VCB panel, 10 nos @ INR 26,00,000 = INR 2,60,00,000",
                                   "Item 2: Relay panel, 2 nos @ INR 5,20,000 = INR 10,40,000", "Total: INR 2,70,40,000"])
    c = bid(tmp_path, "C", FULL + ["Item 1: VCB panel, 10 nos @ INR 24,00,000 = INR 2,50,00,000",      # 10 x 24 L != 2.5 Cr
                                   "Item 2: Relay panel, 2 nos @ INR 20,00,000 = INR 40,00,000",       # > 3x peer median
                                   "Item 2: Relay panel, 2 nos @ INR 20,00,000 = INR 40,00,000",       # duplicate
                                   "Total: INR 3,30,00,000"])
    env = run([a, b, c])
    flags = {a["flag"] for a in vend(env, "C")["anomalies"]}
    assert {"arithmetic_error", "too_high", "duplicate_line"} <= flags
    assert vend(env, "A")["anomalies"] == []
    assert all(a.get("source_ids") for a in vend(env, "C")["anomalies"])


# ======================================================================= acceptance scenario 8 (A3-13)
def test_s8_collusion_screen_needs_two_signals_and_only_flags(tmp_path):
    env = run(docs_for(tmp_path, fixture("s08_collusion.json")))
    sig = env.result["collusion_signals"]
    assert len(sig) == 1
    pair = sig[0]
    assert sorted(v.split()[1] for v in pair["vendors"]) == ["A", "B"]
    kinds = {s["type"] for s in pair["signals"]}
    assert {"IDENTICAL_LINE_PRICES", "SHARED_UNUSUAL_TEXT"} <= kinds and len(pair["signals"]) >= 2
    assert all(s["evidence"] for s in pair["signals"])
    assert "COLLUSION_SIGNALS" in vend(env, "A")["flags"]
    assert vend(env, "A")["status"] == "comparable" and rec_key(env) == "A"   # flag only, never an automatic reject


def test_one_collusion_signal_is_not_enough():
    from app.rules.collusion import collusion_screen
    bids = [{"vendor": "A", "lines": [("x", 100.0)] * 0 + [(f"i{i}", 100.0 + i) for i in range(10)], "text": "alpha"},
            {"vendor": "B", "lines": [(f"i{i}", 100.0 + i) for i in range(10)], "text": "beta"},
            {"vendor": "C", "lines": [(f"i{i}", 150.0 + i) for i in range(10)], "text": "gamma"}]
    assert collusion_screen(bids) == []                                       # identical prices alone: no flag


def test_collusion_shared_contact_and_cover_bid_pattern():
    from app.rules.collusion import collusion_screen
    bids = [{"vendor": "A", "lines": [], "text": "Contact sales@acme-synthetic.example +91 98765 43210", "total": 100.0},
            {"vendor": "B", "lines": [], "text": "Write to bids@acme-synthetic.example", "total": 110.0},
            {"vendor": "C", "lines": [], "text": "Call +91 98765 43210 or bids@acme-synthetic.example", "total": 111.0}]
    sig = collusion_screen(bids)
    kinds = {s["type"] for p in sig for s in p["signals"]}
    assert "SHARED_CONTACT" in kinds and "COVER_BID_PATTERN" in kinds


# ======================================================================= acceptance scenario 9 (X-01)
def test_s9_one_digit_changed_total_is_value_not_in_quote(tmp_path):
    fx = fixture("s09_corrupted_total.json")
    docs = docs_for(tmp_path, fx)
    env = run(docs)
    src = next(s for s in env.sources if s["id"] == vend(env, "A")["quoted_source_id"])
    assert src["verify_status"] == "VERIFIED"
    doc = docs[0]
    line = next(l for l in doc.clean_lines() if l.page == src["page"] and l.n == src["line_start"])
    bad = source_for_line("", doc, line, value=fx["corrupted_value"])
    assert bad["verified"] is False and bad["verify_status"] == "VALUE_NOT_IN_QUOTE"


# ======================================================================= acceptance scenario 10 (property)
def mem_doc(name, lines):
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i)) for i, t in enumerate([f"Quotation - Vendor {name} (SYNTHETIC)"] + lines)]
    return ParsedDocument(f"{name}.pdf", (name * 64)[:64], [Page(1, ls)])


SCOPE = {"freight": "Freight to site", "commissioning": "Site testing and commissioning", "fat": "FAT", "spares": "Spares"}


def _lines(total, priced, gap=None):
    out = []
    for code, words in SCOPE.items():
        if code == gap:
            out.append(f"{words} is not included.")
        elif code in priced:
            out.append(f"{words} is charged separately at INR {priced[code]:,}.")
        else:
            out.append(f"{words} is included in our price.")
    return out + [f"Total: INR {total:,}"]


def _position(env, name):
    ranked = [v for v in env.result["vendors"] if v["status"] == "comparable"]
    ranked.sort(key=lambda v: v["leveled_total"])
    names = [v["vendor"] for v in ranked]
    rec = env.result["recommended"]
    if rec and rec["vendor"] in names:                      # the tie-break winner is first
        names.remove(rec["vendor"])
        names.insert(0, rec["vendor"])
    full = f"Vendor {name} (SYNTHETIC)"
    return names.index(full) if full in names else len(env.result["vendors"]) + 1


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(totals=st.lists(st.integers(min_value=300, max_value=400), min_size=2, max_size=4),
       freight=st.lists(st.one_of(st.none(), st.integers(min_value=5, max_value=40)), min_size=4, max_size=4),
       who=st.integers(min_value=0, max_value=3), gap=st.sampled_from(sorted(SCOPE)))
def test_s10_unpriced_scope_line_never_raises_rank(totals, freight, who, gap):
    names = "PQRS"[:len(totals)]
    who = who % len(totals)
    assume(not (gap == "freight" and freight[who] is not None))      # add a gap to a line the bid included; never drop a price

    def docs(with_gap):
        out = []
        for i, n in enumerate(names):
            priced = {"freight": freight[i] * 100_000} if freight[i] is not None else {}
            g = gap if (with_gap and i == who) else None
            out.append(mem_doc(n, _lines(totals[i] * 100_000, priced, g)))
        return out

    before = _position(run(docs(False)), names[who])
    after = _position(run(docs(True)), names[who])
    assert after >= before


# ======================================================================= A3-08 tie band
def _tie_pair(tmp_path, a_weeks=20, b_weeks=16):
    a = bid(tmp_path, "A", FULL + [f"Validity 90 days. Delivery {a_weeks} weeks.", "Total: INR 4,00,00,000"])
    b = bid(tmp_path, "B", FULL + [f"Validity 90 days. Delivery {b_weeks} weeks.", "Total: INR 4,02,00,000"])
    return [a, b]


def test_tie_band_prefers_lower_price_and_shows_both_totals(tmp_path):
    env = run(_tie_pair(tmp_path))
    rec = env.result["recommended"]
    assert rec_key(env) == "A" and rec["tie_band"] is True
    assert "within 1%: buyer decides" in rec["reason"]
    assert rec["runner_up_gap_abs"] == 200_000 and rec["gap_direction"] == "cheaper"
    assert "cheaper" in rec["gap_text"] and "4.00 Cr" in rec["gap_text"].replace("crore", "Cr") or "Vendor B" in rec["gap_text"]
    assert {t["vendor"].split()[1] for t in rec["tie_totals"]} == {"A", "B"}
    assert any("delivery" in f for f in rec["tie_break_factors"])
    ar = env.result["award_readiness"]
    assert ar["status"] == "READY_WITH_CONDITIONS" and any("buyer decides" in c for c in ar["conditions"])


def test_tie_band_faster_bid_wins_only_when_delivery_matters(tmp_path):
    crit = run(_tie_pair(tmp_path), critical_path=True)
    assert rec_key(crit) == "B" and "more expensive" in crit.result["recommended"]["gap_text"]
    assert crit.result["award_readiness"]["status"] == "READY_WITH_CONDITIONS"
    slack = run(_tie_pair(tmp_path), float_weeks=60)
    assert rec_key(slack) == "A"
    tight = run(_tie_pair(tmp_path), float_weeks=2)
    assert rec_key(tight) == "B"


def test_tie_band_small_delivery_advantage_does_not_override_price(tmp_path):
    env = run(_tie_pair(tmp_path, 20, 17), critical_path=True)      # 3 weeks < tie_delivery_advantage_weeks (4)
    assert rec_key(env) == "A"


def test_clear_winner_gap_direction(tmp_path):
    env = run([bid(tmp_path, "A", FULL + ["Total: INR 4,00,00,000"]), bid(tmp_path, "B", FULL + ["Total: INR 4,40,00,000"])])
    rec = env.result["recommended"]
    assert rec["gap_direction"] == "cheaper" and rec["runner_up_gap_pct"] == 10.0 and "within 1%" not in rec["reason"]


# ======================================================================= A3-12 dual totals and waterfall
def test_waterfall_adds_up_to_the_leveled_total(tmp_path):
    env = run(docs_for(tmp_path, fixture("s01_freight_peer_plug.json")))
    for v in env.result["vendors"]:
        wf = v["waterfall"]
        assert wf[0]["amount"] == v["quoted_total"]
        assert wf[-1]["running_total"] == pytest.approx(v["leveled_total"])
        assert sum(w["amount"] for w in wf[:-1]) == pytest.approx(v["leveled_total"])


# ======================================================================= A3-14 award readiness
def test_award_ready_when_clean_and_trust_checked(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Validity 90 days. Delivery 20 weeks.", "Total: INR 4,00,00,000"])
    b = bid(tmp_path, "B", FULL + ["Validity 90 days. Delivery 20 weeks.", "Total: INR 4,40,00,000"])
    labels = {"Vendor A (SYNTHETIC)": "VERIFIED", "Vendor B (SYNTHETIC)": "VERIFIED"}
    env = run([a, b], trust_labels=labels)
    assert env.result["award_readiness"] == {"status": "READY", "blockers": [], "conditions": []}


def test_award_ready_with_conditions_lists_conditions(tmp_path):
    env = run(docs_for(tmp_path, fixture("s03_bank_guarantee.json")))        # trust not checked: a condition, not a blocker
    ar = env.result["award_readiness"]
    assert ar["status"] == "READY_WITH_CONDITIONS" and ar["conditions"] and not ar["blockers"]


def test_s1_plug_range_is_decision_sensitive(tmp_path):
    env = run(docs_for(tmp_path, fixture("s01_freight_peer_plug.json")))
    sens = next(s for s in env.result["sensitivity"] if s["vendor"] == vend(env, "B")["vendor"])
    assert sens["status"] == "DECISION_SENSITIVE"                          # 0 .. peer max freight for B can change the winner
    ar = env.result["award_readiness"]                                      # a 0.8% gap is a tie (ADR 0007): the buyer decides, with conditions
    assert ar["status"] == "READY_WITH_CONDITIONS" and not ar["blockers"]
    assert any("can change the winner" in c for c in ar["conditions"])


def test_award_not_ready_without_a_recommendation(tmp_path):
    env = run([bid(tmp_path, "A", FULL + ["Total: USD 450,000"])], fx_rates={})
    assert env.result["award_readiness"]["status"] == "NOT_READY"


# ======================================================================= A3-10 merge keeps the rules value
def test_merge_keeps_rules_value_and_records_disagreement(tmp_path):
    from app.agents.a3_bid_leveling.agent import VendorBid, _merge_bid
    doc = bid(tmp_path, "A", FULL + ["Total: INR 4,00,00,000"])
    line = doc.clean_lines()[-1]
    det = VendorBid(doc, "Vendor A", quoted_total=40_000_000, total_line=line)
    llm = VendorBid(doc, "Vendor A", quoted_total=41_000_000, total_line=line)
    warnings: list[str] = []
    out = _merge_bid(llm, det, warnings)
    assert out.quoted_total == 40_000_000
    d = out.disagreements[0]
    assert d["field"] == "quoted_total" and (d["rules_value"], d["model_value"]) == (40_000_000, 41_000_000)
    assert any("rules value used" in w for w in warnings)


# ======================================================================= A3-09 OCR confidence reaches the verifier
def test_low_ocr_total_routes_to_review():
    lines = ["Quotation - Vendor O (SYNTHETIC)"] + FULL + ["Total: INR 3,00,00,000"]
    ls = [Line(1, i + 1, t, (50.0, 800.0 - 18 * i, 400.0, 812.0 - 18 * i), source="ocr", ocr_confidence=0.95)
          for i, t in enumerate(lines)]
    ls[-1] = Line(1, len(lines), lines[-1], ls[-1].bbox, source="ocr", ocr_confidence=0.6)
    o = ParsedDocument("o.pdf", "c" * 64, [Page(1, ls, ocr=True)])
    p = mem_doc("P", FULL + ["Total: INR 3,50,00,000"])
    env = run([o, p], trust_labels={"Vendor O (SYNTHETIC)": "VERIFIED", "Vendor P (SYNTHETIC)": "VERIFIED"})
    vo = vend(env, "O")
    src = next(s for s in env.sources if s["id"] == vo["quoted_source_id"])
    assert src["verify_status"] == "LOW_OCR" and src["source"] == "ocr" and src["ocr_confidence"] == 0.6
    assert "LOW_OCR" in vo["review"]
    assert env.result["award_readiness"]["status"] == "NOT_READY"


def test_records_render_handles_new_fields(tmp_path):
    from app.rag.records import render
    fx = fixture("s05_usd.json")
    env = run(docs_for(tmp_path, fx), fx_rates=fx["fx_rates"])
    text = " ".join(c.text for c in render(env.model_dump()))
    assert "USD" in text and "Award readiness" in text
    env2 = run(docs_for(tmp_path, fixture("s02_freight_no_peer.json")), allowances={})
    assert render(env2.model_dump())
