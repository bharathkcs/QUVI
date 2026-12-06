"""Lead-time model artifacts (spec 13.2 `lead_time`, A5).

Both implementations predict r_q = log(actual / quote) at q = 0.1, 0.5, 0.9 and carry the conformal margin
`qhat` (CQR, computed on the validation split). A5 widens P10/P90 by qhat and converts Pq = quote * exp(r_q).

- LightGBMLeadTime (version 2.x, the spec's algorithm): quantile LightGBM with native categoricals;
  `contributions()` gives per-feature SHAP values on the P50 model (pred_contrib=True) for A5's drivers.
- SklearnLeadTime (version 1.x): gradient-boosted quantile regression kept as the previous, gate-passing
  model; it has no SHAP values, so A5 falls back to one-feature-at-a-time attribution."""
from __future__ import annotations
from typing import Any

import numpy as np
import pandas as pd

LT_CAT = ["category", "rating_class", "manufacturer_region", "customization", "order_quarter"]
LT_NUM = ["quantity", "market_tightness_index", "tariff_exposure", "expedite_requested", "vendor_on_time_rate", "vendor_quoted_weeks"]
QUANTILES = (0.1, 0.5, 0.9)


class LightGBMLeadTime:
    kind = "lightgbm"

    def __init__(
        self, models: dict[float, Any], categories: dict[str, list[str]], qhat: float, category_counts: dict[str, Any], params: dict[str, Any]
    ):
        self.models, self.categories, self.qhat, self.category_counts, self.params = models, categories, qhat, category_counts, params

    def frame(self, X: pd.DataFrame) -> pd.DataFrame:
        x = X[LT_CAT + LT_NUM].copy()
        for c in LT_CAT:
            x[c] = pd.Categorical(x[c].astype(str), categories=self.categories[c])  # unseen category -> NaN (LightGBM handles it)
        for c in LT_NUM:
            x[c] = pd.to_numeric(x[c], errors="coerce").astype(float)
        return x

    def predict_quantiles(self, X: pd.DataFrame) -> dict[float, np.ndarray]:
        f = self.frame(X)
        return {q: np.asarray(m.predict(f), float) for q, m in self.models.items()}

    def contributions(self, X: pd.DataFrame) -> list[dict[str, float]]:
        """SHAP values of the P50 model in log(actual/quote) space; the last column of pred_contrib is the bias."""
        f = self.frame(X)
        raw = np.asarray(self.models[0.5].booster_.predict(f, pred_contrib=True))
        cols = LT_CAT + LT_NUM
        return [{c: float(r[i]) for i, c in enumerate(cols)} | {"_bias": float(r[-1])} for r in raw]


class SklearnLeadTime:
    kind = "sklearn_gbr"

    def __init__(self, models: dict[float, Any], qhat: float, category_counts: dict[str, Any]):
        self.models, self.qhat, self.category_counts = models, qhat, category_counts

    def predict_quantiles(self, X: pd.DataFrame) -> dict[float, np.ndarray]:
        return {q: np.asarray(m.predict(X[LT_CAT + LT_NUM]), float) for q, m in self.models.items()}

    def contributions(self, X: pd.DataFrame) -> None:
        return None


class ConformalLeadTime(LightGBMLeadTime):
    """Version 3.x (A5-04): one LightGBM P50 model of log(actual/quote) trained on the OLDER orders of a
    time-ordered split, with a split-conformal interval [r50 + lo, r50 + hi] whose offsets are residual
    quantiles on a separate, newer calibration split. `qhat` is 0: the offsets already carry the margin."""

    kind = "lightgbm_split_conformal"

    def __init__(
        self,
        model: Any,
        categories: dict[str, list[str]],
        lo: float,
        hi: float,
        coverage_target: float,
        category_counts: dict[str, Any],
        params: dict[str, Any],
        group_bands: dict[str, list[float]] | None = None,
    ) -> None:
        super().__init__({0.5: model}, categories, 0.0, category_counts, params)
        self.lo, self.hi, self.coverage_target = float(lo), float(hi), float(coverage_target)
        self.group_bands = {str(k): [float(v[0]), float(v[1])] for k, v in (group_bands or {}).items()}  # per category (W5)

    def predict_quantiles(self, X: pd.DataFrame) -> dict[float, np.ndarray]:
        r50 = np.asarray(self.models[0.5].predict(self.frame(X)), float)
        if not self.group_bands:
            return {0.1: r50 + self.lo, 0.5: r50, 0.9: r50 + self.hi}
        from app.ml.lead_time_calibration import offsets_for

        lo, hi = offsets_for(X["category"], (self.lo, self.hi), self.group_bands)
        return {0.1: r50 + lo, 0.5: r50, 0.9: r50 + hi}
