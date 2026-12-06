"""W5: calibration helpers for the lead-time conformal intervals (split-conformal on a time-ordered calibration slice).

- Adaptive groups: one offset pair per category (the only group the training history carries; the dataset has no
  quote-basis column, so quote-basis groups are handled in the agent by abstaining on bases the model never saw).
- Small groups are widened: a group with fewer than MIN_GROUP calibration rows uses the pooled band times
  SMALL_GROUP_WIDEN; a larger one blends its own band with the pooled band, weight n / (n + BLEND_K).
- Shift margin: a rolling-origin backtest on OLDER folds (never the test fold) measures how far the forward coverage
  falls below the target when the calibration slice is a few quarters old; the nominal level is raised by that gap.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

MIN_GROUP = 15
BLEND_K = 30
SMALL_GROUP_WIDEN = 1.15
MAX_NOMINAL = 0.92
BACKTEST_SHIFTS = (2, 3, 4)          # quarters between the fold's test window and the newest data


def conformal_offsets(residuals: np.ndarray, coverage: float) -> tuple[float, float]:
    """Finite-sample split-conformal residual quantiles for a central `coverage` interval."""
    e = np.sort(np.asarray(residuals, float))
    n = len(e)
    if n < 2:
        raise ValueError("conformal calibration needs at least 2 residuals")
    a = (1 - coverage) / 2
    k_lo = max(1, math.floor((n + 1) * a))
    k_hi = min(n, math.ceil((n + 1) * (1 - a)))
    return float(e[k_lo - 1]), float(e[k_hi - 1])


def group_bands(groups: pd.Series, residuals: np.ndarray, coverage: float) -> tuple[tuple[float, float], dict[str, list[float]]]:
    """Pooled band and one band per group, widened for small groups (see module docstring)."""
    pooled = conformal_offsets(residuals, coverage)
    out: dict[str, list[float]] = {}
    for g in sorted(groups.astype(str).unique()):
        mask = (groups.astype(str) == g).values
        n = int(mask.sum())
        if n < MIN_GROUP:
            out[g] = [pooled[0] * SMALL_GROUP_WIDEN, pooled[1] * SMALL_GROUP_WIDEN]
            continue
        own = conformal_offsets(residuals[mask], coverage)
        w = n / (n + BLEND_K)
        out[g] = [w * own[0] + (1 - w) * pooled[0], w * own[1] + (1 - w) * pooled[1]]
    return pooled, out


def offsets_for(groups: pd.Series, pooled: tuple[float, float], bands: dict[str, list[float]]) -> tuple[np.ndarray, np.ndarray]:
    """Per-row (lo, hi); an unseen group gets the pooled band widened like a small group."""
    unseen = [pooled[0] * SMALL_GROUP_WIDEN, pooled[1] * SMALL_GROUP_WIDEN]
    pairs = [bands.get(str(g), unseen) for g in groups]
    arr = np.asarray(pairs, float).reshape(-1, 2)
    return arr[:, 0], arr[:, 1]


def adjusted_nominal(target: float, forward_coverages: list[float]) -> float:
    """Raise the nominal level by the average forward shortfall (never lower it), capped at MAX_NOMINAL."""
    if not forward_coverages:
        return target
    gap = max(0.0, target - float(np.mean(forward_coverages)))
    return min(MAX_NOMINAL, target + gap)


Predictor = Callable[[pd.DataFrame], Any]


def _log_ratio(d: pd.DataFrame) -> np.ndarray:
    return np.asarray(np.log(d.actual_lead_time_weeks.values / d.vendor_quoted_weeks.values))


def backtest_coverages(df: pd.DataFrame, fit_fn: Callable[[pd.DataFrame], Predictor], target: float,
                       quarter_key: Callable[[str], tuple[int, int]],
                       test_q: int, calib_q: int) -> list[float]:
    """Forward P10-P90 coverage of the pooled band on older rolling folds. `fit_fn(train) -> predict(df) -> r50`."""
    qs = sorted(df.order_quarter.astype(str).unique(), key=quarter_key)
    q = df.order_quarter.astype(str)
    out: list[float] = []
    for shift in BACKTEST_SHIFTS:
        end = len(qs) - shift
        test, calib = set(qs[end - test_q:end]), set(qs[end - test_q - calib_q:end - test_q])
        train = df[q.isin(set(qs[:end - test_q - calib_q]))]
        if train.order_quarter.nunique() < 5:
            continue
        predict = fit_fn(train)
        ca, te = df[q.isin(calib)], df[q.isin(test)]
        lo, hi = conformal_offsets(_log_ratio(ca) - predict(ca), target)
        resid = _log_ratio(te) - predict(te)
        out.append(float(np.mean((resid >= lo) & (resid <= hi))))
    return out
