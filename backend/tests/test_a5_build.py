"""A5-02 vendor slip shift, A5-03 quote text in the agent, A5-04 time-ordered split / split-conformal / abstain /
relative P50 gate, A5-06 seasonal rules."""
import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.agents.a5_lead_time import agent as a5
from app.agents.a5_lead_time.agent import LeadTimeAgent
from app.agents.a5_lead_time.history import (SHRINK_K, category_log_means, seasonal_shifts, vendor_slip_shift)
from app.ml import lead_time_conformal as ltc

TODAY = date(2026, 12, 4)


def _run(**kw):
    args = dict(item_code="SWG-01", category="MV switchgear", rating_class="15kV", vendor_quote_weeks=62,
                manufacturer_region="India", order_date=date(2026, 8, 10), today=TODAY)
    args.update(kw)
    return LeadTimeAgent().run(**args)


# ------------------------------------------------------------------ A5-02
def test_vendor_shift_shrinks_toward_category_mean():
    hist = [{"quoted_weeks": 20, "actual_weeks": 20 * math.exp(0.2)}] * 10        # vendor slips 0.2 in log terms
    s = vendor_slip_shift(hist, category_mean=0.05, vendor="Vendor X (synthetic)")
    w = 10 / (10 + SHRINK_K)
    assert SHRINK_K == 2 and s["n"] == 10
    assert s["log_shift"] == pytest.approx(w * 0.2 + (1 - w) * 0.05, abs=1e-9)
    assert s["delta_vs_category"] == pytest.approx(s["log_shift"] - 0.05, abs=1e-9)
    assert "little history" not in s["text"]


def test_vendor_shift_little_history_uses_category():
    s = vendor_slip_shift([{"quoted_weeks": 10, "actual_weeks": 15}] * 2, category_mean=0.04, vendor="V")
    assert s["log_shift"] == pytest.approx(0.04) and s["delta_vs_category"] == 0.0 and "little history for this vendor" in s["text"]
    none = vendor_slip_shift(None, category_mean=0.04, vendor=None)
    assert none["n"] == 0 and "little history for this vendor" in none["text"]


def test_category_means_from_dev_data():
    m = category_log_means()
    assert "MV switchgear" in m and all(-1 < v < 1 for v in m.values())


def test_no_silent_vendor_on_time_default():
    r = _run().result
    assert r["vendor_on_time_rate"] is None
    miss = {m["field"]: m["reason"] for m in r["missing_inputs"]}
    assert "vendor_on_time_rate" in miss and "not provided" in miss["vendor_on_time_rate"]
    r2 = _run(features={"vendor_on_time_rate": 0.9}).result
    assert r2["vendor_on_time_rate"] == 0.9 and "vendor_on_time_rate" not in {m["field"] for m in r2["missing_inputs"]}


def test_vendor_history_moves_p50():
    slow = [{"quoted_weeks": 50, "actual_weeks": 70}] * 12
    base, late = _run().result, _run(vendor="Vendor S (synthetic)", vendor_history=slow).result
    assert late["weeks"]["p50"] > base["weeks"]["p50"]
    assert late["vendor_shift"]["n"] == 12 and base["vendor_shift"]["n"] == 0
    assert "little history for this vendor" in base["vendor_shift"]["text"]


# ------------------------------------------------------------------ A5-03 in the agent
def test_quote_text_parsed_and_recorded():
    r = _run(vendor_quote_weeks=None, quote_text="56-62 weeks ex-works from PO").result
    assert r["vendor_quote_weeks"] == 62 and r["quote_range_weeks"] == [56, 62]
    assert r["quote_basis"] == "ex_works" and r["parsed_from"] == "56-62 weeks ex-works from PO" and r["ambiguous"] is False


def test_ambiguous_quote_date_needs_human():
    e = _run(vendor_quote_weeks=None, quote_text="ready 03/04")
    assert e.status == "insufficient_data" and e.result["ambiguous"] is True and "03/04" in e.handoff_reason


# ------------------------------------------------------------------ A5-04
def test_time_ordered_split_is_ordered():
    df = pd.read_csv(ltc.DATA_PATH)
    tr, ca, te = ltc.time_split(df)
    key = ltc.quarter_key
    assert max(map(key, tr.order_quarter)) < min(map(key, ca.order_quarter))
    assert max(map(key, ca.order_quarter)) < min(map(key, te.order_quarter))
    assert len(tr) + len(ca) + len(te) == len(df)


def test_split_conformal_offsets_cover():
    rng = np.random.default_rng(0)
    res = rng.normal(0, 0.1, 2000)
    lo, hi = ltc.conformal_offsets(res, coverage=0.80)
    new = rng.normal(0, 0.1, 20000)
    cov = np.mean((new >= lo) & (new <= hi))
    assert 0.78 <= cov <= 0.83 and lo < 0 < hi


def _v3_card():
    from app.ml import registry
    return registry.version_card("lead_time", ltc.VERSION)


def test_relative_gate_falls_back_to_baseline_and_says_so(monkeypatch):
    card = _v3_card()
    failed = {**card, "passed_gate": False, "active": False,
              "gates": {**card["gates"], "P50 MAE beats vendor quote (time-ordered test)": False}}
    monkeypatch.setattr(a5, "load_model", lambda name: (None, failed))
    r = _run().result
    assert r["method"] == "baseline_shift"
    assert "did not beat the vendor quote" in r["method_note"]
    assert r["weeks"]["p10"] < r["weeks"]["p50"] < r["weeks"]["p90"]


def test_ood_basis_abstains_low_confidence():
    e = _run(quote_basis="unknown")
    r = e.result
    assert r["abstained"] is True and r["confidence_label"] == "low confidence"
    assert r["weeks"]["p50"] == 62 and r["weeks"]["p10"] < 62 < r["weeks"]["p90"]
    assert e.confidence_band == "low"


def test_ood_category_abstains():
    r = _run(category="Widget", rating_class=None, manufacturer_region=None).result
    assert r["abstained"] is True and r["confidence_label"] == "low confidence" and r["method"] == "quote_only"


def test_time_ordered_card_is_gated_and_promoted():
    """3.0.0 passes its time-ordered dev gates and the blind acceptance check (W5), so it is the current model."""
    card = _v3_card()
    m = card["metrics"]
    assert card["split"] == "time_ordered" and card["conformal"]["coverage_target"] == 0.80
    assert m["mae_weeks"] < m["mae_quote_weeks"] and 0.78 <= m["coverage_p10_p90"] <= 0.86 and card["passed_gate"]
    blind = card["blind_acceptance"]
    assert all(blind[k]["p50_mae"] < blind[k]["quote_mae"] and 0.78 <= blind[k]["coverage"] <= 0.86
               for k in ("B-LEAD_v1", "B-LEAD_v2"))
    _, cur = a5.load_model("lead_time")
    assert cur["version"] == ltc.VERSION


def test_conformal_model_path_when_current(monkeypatch):
    from app.ml import registry
    card = _v3_card()
    model = registry.load_artifact("lead_time", ltc.VERSION)
    monkeypatch.setattr(a5, "load_model", lambda name: (model, card))
    r = _run().result
    assert r["method"] == "ml" and r["coverage_target"] == 0.80 and r["model_version"] == "lead_time@3.0.0"
    assert r["weeks"]["p10"] < r["weeks"]["p50"] < r["weeks"]["p90"]
    q = model.predict_quantiles(pd.DataFrame([{**card["feature_medians"], "category": "MV switchgear", "rating_class": "15kV",
                                               "manufacturer_region": "India", "customization": "configured",
                                               "order_quarter": "2026Q3", "vendor_quoted_weeks": 62}]))
    lo, hi = card["conformal"]["group_bands"]["MV switchgear"]
    assert q[0.9][0] - q[0.5][0] == pytest.approx(hi) and q[0.1][0] - q[0.5][0] == pytest.approx(lo)


# ------------------------------------------------------------------ A5-06
def test_seasonal_cny_shift_with_source():
    s = seasonal_shifts("East Asia", completion=date(2027, 2, 5))
    cny = [x for x in s if x["id"] == "chinese_new_year"]
    assert cny and cny[0]["shift_days"] > 0 and cny[0]["source"] and cny[0]["applies_to"] == "fabrication"
    assert not [x for x in seasonal_shifts("Europe", completion=date(2027, 2, 5)) if x["id"] == "chinese_new_year"]
    mon = [x for x in seasonal_shifts("India", completion=date(2027, 7, 10)) if x["id"] == "monsoon"]
    assert mon and mon[0]["applies_to"] == "transport"


def test_seasonal_applied_in_agent():
    # quote_only path: P50 = 22 * 1.07 = 23.5 weeks after 1 Sep 2026 -> about 12 Feb 2027, inside the CNY window
    base = dict(category="Widget", rating_class=None, manufacturer_region="East Asia", release_date=date(2026, 9, 1))
    plain = _run(**{**base, "manufacturer_region": "Europe"}, vendor_quote_weeks=22).result
    r = _run(**base, vendor_quote_weeks=22).result
    fab = [s for s in r["seasonal"] if s["applies_to"] == "fabrication"]
    assert fab and fab[0]["id"] == "chinese_new_year"
    assert r["weeks"]["p50"] == pytest.approx(plain["weeks"]["p50"] + fab[0]["shift_days"] / 7, abs=0.11)
    assert any("Chinese New Year" in d["text"] and d.get("source") for d in r["drivers"])


def test_a5_persists_quote_basis_columns():
    from types import SimpleNamespace

    from app import models as M
    from app import persist
    env = _run(vendor_quote_weeks=None, quote_text="CW 32 2027 ex-works")
    added = []
    persist._a5(SimpleNamespace(add=added.append), None, env, SimpleNamespace(id="run-a5-persist"), SimpleNamespace(id="it"), None)
    row = added[0]
    assert isinstance(row, M.LeadTimePrediction)
    assert row.quote_basis == "ex_works" and row.parsed_from == "CW 32 2027 ex-works" and row.ambiguous is False
