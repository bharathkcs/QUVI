"""A5-04: time-ordered evaluation and split-conformal intervals for lead time.

    python -m app.ml.lead_time_conformal      # trains and registers and promotes lead_time 3.0.0 (gated)

1. Time-ordered split by order quarter: train = oldest quarters, calibration = the next ones, test = the newest
   (the dataset's random `split` column is ignored here).
2. P50 = LightGBM quantile model of r = log(actual / quote), hyper-parameters chosen on the last two quarters of
   the train split only, then refit on all of train.
3. Split-conformal interval on the calibration residuals e = r - r50: [r50 + q_lo, r50 + q_hi] with finite-sample
   ranks for an 80% target (P10-P90).
4. Gates on the test split (relative, not absolute): the P50 must beat "trust the quote" on MAE, and P10-P90
   coverage must sit in [0.78, 0.86]. If the P50 gate fails, A5 uses "quote + category/vendor shift" and says so;
   the shift baseline and its own conformal band are stored in the card for that purpose.
"""
from __future__ import annotations
from typing import TYPE_CHECKING
from collections.abc import Callable
from typing import Any

import itertools
from functools import lru_cache

import numpy as np
import pandas as pd

from app.config import REPO_ROOT
from app.ml import lead_time_calibration as cal
from app.ml.lead_time_model import LT_CAT, LT_NUM, ConformalLeadTime, LightGBMLeadTime

if TYPE_CHECKING:
    from lightgbm import LGBMRegressor

DATA_PATH = REPO_ROOT / "datasets/lead_time/lead_time_history.csv"
COVERAGE_TARGET = 0.80
COVERAGE_BAND = (0.78, 0.86)
TEST_QUARTERS, CALIB_QUARTERS = 2, 3
MIN_CATEGORY_CALIB = 15             # below this many calibration rows a category uses the pooled band
SEED = 42
VERSION = "3.0.0"
GRID = list(itertools.product([7, 15], [0.03, 0.06], [200, 500], [20, 40]))   # num_leaves, lr, n_estimators, min_child


def quarter_key(q: str) -> tuple[int, int]:
    y, n = str(q).upper().split("Q")
    return int(y), int(n)


def time_split(df: pd.DataFrame, test_q: int = TEST_QUARTERS, calib_q: int = CALIB_QUARTERS) -> tuple[Any, Any, Any]:
    qs = sorted(df.order_quarter.astype(str).unique(), key=quarter_key)
    if len(qs) < test_q + calib_q + 2:
        raise ValueError(f"need at least {test_q + calib_q + 2} quarters for a time-ordered split, got {len(qs)}")
    test, calib = set(qs[-test_q:]), set(qs[-(test_q + calib_q):-test_q])
    q = df.order_quarter.astype(str)
    return df[~q.isin(test | calib)], df[q.isin(calib)], df[q.isin(test)]


def target(d: pd.DataFrame) -> np.ndarray:
    log_ratio: np.ndarray = np.log(d.actual_lead_time_weeks.values / d.vendor_quoted_weeks.values)
    return log_ratio


def conformal_offsets(residuals: np.ndarray, coverage: float = COVERAGE_TARGET) -> tuple[float, float]:
    """Split-conformal residual quantiles with finite-sample ranks (see lead_time_calibration)."""
    return cal.conformal_offsets(residuals, coverage)


def _pinball(y: Any, yp: Any, q: float=0.5) -> float:
    e = y - yp
    return float(np.mean(np.maximum(q * e, (q - 1) * e)))


def _fit(tr: pd.DataFrame, cats: dict[str, Any], nl: Any, lr: Any, ne: Any, mc: Any) -> tuple[LGBMRegressor, LightGBMLeadTime]:
    import lightgbm as lgb
    shell = LightGBMLeadTime({}, cats, 0.0, {}, {})
    m = lgb.LGBMRegressor(objective="quantile", alpha=0.5, num_leaves=nl, learning_rate=lr, n_estimators=ne, min_child_samples=mc,
                          random_state=SEED, deterministic=True, force_col_wise=True, verbose=-1)
    return m.fit(shell.frame(tr), target(tr)), shell


def serving_view(d: pd.DataFrame, medians: dict[str, float]) -> pd.DataFrame:
    """The rows as A5 sees them in production: order-level features the quote does not carry take the configured
    defaults (config/risk.yaml lead_time_defaults) and the vendor on-time rate takes the training median. Calibrating
    on this view keeps the interval honest about the information actually available at serving time."""
    from app.config import load_yaml
    defaults = dict(load_yaml("risk.yaml")["lead_time_defaults"])
    return d.assign(**defaults, vendor_on_time_rate=medians["vendor_on_time_rate"])


def _predictor(tr: pd.DataFrame, params: dict[str, Any]) -> Callable[[Any], Any]:
    """Fit on `tr` with the chosen hyper-parameters and return predict(df) -> r50 on the serving view."""
    cats = {c: sorted(tr[c].astype(str).unique()) for c in LT_CAT}
    m, shell = _fit(tr, cats, *params.values())
    med = {"vendor_on_time_rate": float(tr.vendor_on_time_rate.median())}
    return lambda d: m.predict(shell.frame(serving_view(d, med)))


def _choose_params(tr: pd.DataFrame, cats: dict[str, Any]) -> dict[str, Any]:
    """Hyper-parameters chosen on an inner time-ordered tail of the train split (never calib or test)."""
    inner_tr, _, inner_va = _inner(tr)
    best = None
    for nl, lr, ne, mc in GRID:
        m, shell = _fit(inner_tr, cats, nl, lr, ne, mc)
        s = _pinball(target(inner_va), m.predict(shell.frame(inner_va)))
        if best is None or s < best[0]:
            best = (s, {"num_leaves": nl, "learning_rate": lr, "n_estimators": ne, "min_child_samples": mc})
    if best is None:
        raise RuntimeError("empty conformal tuning grid")
    return best[1]


def _inner(tr: pd.DataFrame) -> tuple[Any, None, Any]:
    qs = sorted(tr.order_quarter.astype(str).unique(), key=quarter_key)
    va = set(qs[-2:])
    q = tr.order_quarter.astype(str)
    return tr[~q.isin(va)], None, tr[q.isin(va)]


def _interval_metrics(quote: str | None, act: Any, p10: float, p50: float, p90: float) -> dict[str, Any]:
    return {"mae_weeks": float(np.mean(np.abs(p50 - act))), "coverage_p10_p90": float(np.mean((act >= p10) & (act <= p90))),
            "p50_within_20pct": float(np.mean(np.abs(p50 - act) / act <= 0.20)), "median_bias": float(np.median((p50 - act) / act))}


def category_means(tr: pd.DataFrame) -> dict[str, float]:
    return {str(k): float(v) for k, v in tr.assign(_r=target(tr)).groupby("category")["_r"].mean().items()}


def _category_bands(ca: pd.DataFrame, values: np.ndarray, pooled: tuple[float, float]) -> dict[str, list[float]]:
    out = {}
    for c in sorted(ca.category.unique()):
        k = (ca.category == c).values
        out[str(c)] = list(conformal_offsets(values[k])) if k.sum() >= MIN_CATEGORY_CALIB else list(pooled)
    return out


def evaluate(df: pd.DataFrame | None = None) -> dict[str, Any]:
    """Fit on train, calibrate on calib, score on test. Returns the artifact and every number the card and the
    report (scripts/lead_time_report.py) need."""
    df = pd.read_csv(DATA_PATH) if df is None else df
    tr, ca, te = time_split(df)
    cats = {c: sorted(tr[c].astype(str).unique()) for c in LT_CAT}
    params = _choose_params(tr, cats)
    m, shell = _fit(tr, cats, *params.values())
    med = {"vendor_on_time_rate": float(tr.vendor_on_time_rate.median())}
    r_ca, r_te = m.predict(shell.frame(serving_view(ca, med))), m.predict(shell.frame(serving_view(te, med)))
    r_te_full = m.predict(shell.frame(te))
    fwd = cal.backtest_coverages(df, lambda t: _predictor(t, params), COVERAGE_TARGET, quarter_key, TEST_QUARTERS, CALIB_QUARTERS)
    nominal = cal.adjusted_nominal(COVERAGE_TARGET, fwd)
    (lo, hi), bands = cal.group_bands(ca.category, target(ca) - r_ca, nominal)
    lo_te, hi_te = cal.offsets_for(te.category, (lo, hi), bands)
    model = ConformalLeadTime(m, cats, lo, hi, COVERAGE_TARGET, tr.category.value_counts().to_dict(),
                              {"chosen": params, "nominal_level": nominal, "backtest_forward_coverage": fwd}, group_bands=bands)

    cmeans = category_means(tr)
    pooled_mean = float(np.mean(target(tr)))
    shift_ca = ca.category.map(cmeans).fillna(pooled_mean).values
    shift_te = te.category.map(cmeans).fillna(pooled_mean).values
    b_lo, b_hi = conformal_offsets(target(ca) - shift_ca)
    raw_lo, raw_hi = conformal_offsets(target(ca))                                  # "trust the quote" band (abstain)
    q, a = te.vendor_quoted_weeks.values, te.actual_lead_time_weeks.values
    full_cov = float(np.mean((a >= q * np.exp(r_te_full + lo_te)) & (a <= q * np.exp(r_te_full + hi_te))))
    m_met = _interval_metrics(q, a, q * np.exp(r_te + lo_te), q * np.exp(r_te), q * np.exp(r_te + hi_te))
    s_met = _interval_metrics(q, a, q * np.exp(shift_te + b_lo), q * np.exp(shift_te), q * np.exp(shift_te + b_hi))
    q_met = _interval_metrics(q, a, q * np.exp(raw_lo), q, q * np.exp(raw_hi))
    m_met["coverage_full_features"] = full_cov
    per_cat = {}
    for c in sorted(te.category.unique()):
        k = (te.category == c).values
        per_cat[str(c)] = {"n": int(k.sum()),
                           "model_mae": float(np.mean(np.abs(q[k] * np.exp(r_te[k]) - a[k]))),
                           "quote_mae": float(np.mean(np.abs(q[k] - a[k]))),
                           "shift_mae": float(np.mean(np.abs(q[k] * np.exp(shift_te[k]) - a[k]))),
                           "model_coverage": float(np.mean((a[k] >= q[k] * np.exp(r_te[k] + lo_te[k]))
                                                         & (a[k] <= q[k] * np.exp(r_te[k] + hi_te[k])))),
                           "shift_coverage": float(np.mean((a[k] >= q[k] * np.exp(shift_te[k] + b_lo))
                                                           & (a[k] <= q[k] * np.exp(shift_te[k] + b_hi))))}
    split = {"train_quarters": _qrange(tr), "calib_quarters": _qrange(ca), "test_quarters": _qrange(te),
             "n_train": len(tr), "n_calib": len(ca), "n_test": len(te)}
    return {"model": model, "params": params, "split": split, "model_metrics": m_met, "shift_metrics": s_met, "quote_metrics": q_met,
            "per_category": per_cat, "category_means": cmeans, "pooled_mean": pooled_mean, "conformal": (lo, hi),
            "shift_band": (b_lo, b_hi), "quote_band": (raw_lo, raw_hi),
            "category_quote_bands": _category_bands(ca, target(ca), (raw_lo, raw_hi)),
            "feature_medians": {c: float(tr[c].median()) for c in LT_NUM if c != "vendor_quoted_weeks"}}


def _qrange(d: pd.DataFrame) -> str:
    qs = sorted(d.order_quarter.astype(str).unique(), key=quarter_key)
    return f"{qs[0]}..{qs[-1]}"


def gates(model_metrics: dict[str, Any], quote_mae: float) -> dict[str, bool]:
    return {"P50 MAE beats vendor quote (time-ordered test)": model_metrics["mae_weeks"] < quote_mae,
            "P10-P90 coverage in [0.78,0.86] (time-ordered test)": COVERAGE_BAND[0] <= model_metrics["coverage_p10_p90"] <= COVERAGE_BAND[1]}


def card_for(ev: dict[str, Any], data_hash: str) -> dict[str, Any]:
    mm, sm, qm = ev["model_metrics"], ev["shift_metrics"], ev["quote_metrics"]
    g = gates(mm, qm["mae_weeks"])
    lo, hi = ev["conformal"]
    return {
        "task": "delivery range (P50 of log(actual/quote) + split-conformal P10/P90), time-ordered split",
        "data_hash": data_hash, "features": LT_CAT + LT_NUM, "baseline": "trust the vendor quote",
        "algorithm": "LightGBM quantile regression (alpha 0.5) + split-conformal residual interval",
        "split": "time_ordered", "split_detail": ev["split"], "hyperparameters": ev["params"],
        "metrics": {**mm, "mae_quote_weeks": qm["mae_weeks"], "quote_within_20pct": qm["p50_within_20pct"],
                    "quote_median_bias": qm["median_bias"], "n_test": ev["split"]["n_test"],
                    "baseline_shift_mae_weeks": sm["mae_weeks"], "baseline_shift_coverage_p10_p90": sm["coverage_p10_p90"]},
        "gates": g, "passed_gate": all(g.values()), "qhat": 0.0,
        "conformal": {"coverage_target": COVERAGE_TARGET, "lo": lo, "hi": hi, "nominal_level": ev["model"].params["nominal_level"],
                      "backtest_forward_coverage": ev["model"].params["backtest_forward_coverage"],
                      "group_bands": ev["model"].group_bands, "n_calib": ev["split"]["n_calib"],
                      "method": "split conformal on log(actual/quote) residuals of the P50 model on the serving view (defaults for "
                                "features the quote lacks), per-category bands, small groups widened, finite-sample ranks"},
        "baseline_shift": {"category_log_means": ev["category_means"], "pooled_log_mean": ev["pooled_mean"],
                           "lo": ev["shift_band"][0], "hi": ev["shift_band"][1], "metrics": sm,
                           "passed_coverage": COVERAGE_BAND[0] <= sm["coverage_p10_p90"] <= COVERAGE_BAND[1]},
        "quote_band": {"pooled": list(ev["quote_band"]), "by_category": ev["category_quote_bands"]},
        "per_category": ev["per_category"], "feature_medians": ev["feature_medians"],
        "category_counts": ev["model"].category_counts,
        "drivers": "SHAP values (pred_contrib) on the P50 model",
        "limitations": ("Synthetic history; quarters only (no order dates). Trained on the oldest quarters, so it has seen less "
                        "data than 2.0.0. Seasonal rules (A5-06) are added by the agent after the model and are not part of "
                        "these metrics. Versions 1.0.0 and 2.0.0 are kept and can be made current again."),
    }


# Promotion record (W5, 2026-12-05): calibration was rebuilt from dev data only (serving-view residuals, per-category
# bands, small-group widening, shift margin from older folds). The sealed blind sets were then scored once, as an
# acceptance check and never as a tuning set: B-LEAD v1 P50 MAE 9.04 vs quote 11.06, coverage 0.807; v2 P50 MAE 7.71 vs
# quote 9.63, coverage 0.787. Both inside [0.78, 0.86] and below the quote baseline, so 3.0.0 is made current.
# With time-ordered vendor history added on v2, coverage is 0.777 (slightly under the band; the vendor shift moves P10/P90).
BLIND_ACCEPTANCE = {"B-LEAD_v1": {"p50_mae": 9.04, "quote_mae": 11.06, "coverage": 0.807},
                    "B-LEAD_v2": {"p50_mae": 7.71, "quote_mae": 9.63, "coverage": 0.787},
                    "B-LEAD_v2_with_vendor_history": {"p50_mae": 7.38, "quote_mae": 9.63, "coverage": 0.777},
                    "note": "scored once after calibration was fixed on dev data; not tuned to blind rows"}


def train_and_register(make_current: bool = True) -> dict[str, Any]:
    from app.ml import registry
    ev = evaluate()
    card = card_for(ev, registry.file_hash(DATA_PATH))
    card["blind_acceptance"] = BLIND_ACCEPTANCE
    boosters = {"model_q50.txt": ev["model"].models[0.5].booster_.model_to_string()}
    return registry.save("lead_time", VERSION, ev["model"], card, extra_files=boosters, make_current=make_current and card["passed_gate"])


@lru_cache(maxsize=1)
def dev_category_log_means() -> dict[str, float]:
    """Category mean log(actual/quote) over the train part of the time-ordered split (used when no card carries it)."""
    tr, _, _ = time_split(pd.read_csv(DATA_PATH))
    return category_means(tr)


@lru_cache(maxsize=1)
def dev_feature_medians() -> dict[str, float]:
    tr, _, _ = time_split(pd.read_csv(DATA_PATH))
    return {c: float(tr[c].median()) for c in LT_NUM if c != "vendor_quoted_weeks"}


if __name__ == "__main__":                                   # pragma: no cover
    c = train_and_register()
    print(c["version"], c["passed_gate"], c["gates"], {k: round(v, 3) for k, v in c["metrics"].items() if isinstance(v, float)})
