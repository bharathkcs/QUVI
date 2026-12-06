"""Inference-only model objects rebuilt from the safe artifact format (W7, replaces pickle).

They reproduce the prediction maths of the training-time objects exactly (verified to 1e-9 by
tests/test_ml_artifact_format.py) without carrying any executable state:

- IsotonicCalibrator: piecewise-linear interpolation of an IsotonicRegression (out_of_bounds="clip").
- BoosterClassifier / BoosterRegressor: a LightGBM Booster loaded from its own text format.
- OneHotPassthrough + TreeEnsemble: the ColumnTransformer(OneHotEncoder, passthrough) + GradientBoosting
  pipelines of the 1.x models, as plain arrays (trees compare float32 features, as scikit-learn does).
- InferencePipeline: transform steps followed by a final estimator.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]


class IsotonicCalibrator:
    """Monotone calibration curve: linear interpolation between fitted thresholds, inputs clipped to the fitted range."""

    def __init__(self, x: ArrayLike, y: ArrayLike) -> None:
        self.x_thresholds = np.asarray(x, dtype=np.float64)
        self.y_thresholds = np.asarray(y, dtype=np.float64)

    def predict(self, p: ArrayLike) -> FloatArray:
        t = np.clip(np.asarray(p, dtype=np.float64), self.x_thresholds[0], self.x_thresholds[-1])
        return np.asarray(np.interp(t, self.x_thresholds, self.y_thresholds), dtype=np.float64)


class _Booster(Protocol):
    def predict(self, data: Any, **kwargs: Any) -> Any: ...


class BoosterRegressor:
    """The predict surface of lightgbm.LGBMRegressor backed by a Booster (also exposes `booster_` for SHAP)."""

    def __init__(self, booster: _Booster) -> None:
        self.booster_ = booster

    def predict(self, X: pd.DataFrame) -> FloatArray:
        return np.asarray(self.booster_.predict(X), dtype=np.float64)


class BoosterClassifier:
    """The predict / predict_proba surface of lightgbm.LGBMClassifier backed by a Booster."""

    def __init__(self, booster: _Booster, classes: NDArray[Any]) -> None:
        self.booster_, self.classes_ = booster, np.asarray(classes)

    def predict_proba(self, X: pd.DataFrame) -> FloatArray:
        raw = np.asarray(self.booster_.predict(X), dtype=np.float64)
        return raw if raw.ndim == 2 else np.vstack((1.0 - raw, raw)).T

    def predict(self, X: pd.DataFrame) -> NDArray[Any]:
        return self.classes_[np.argmax(self.predict_proba(X), axis=1)]


@dataclass(frozen=True)
class OneHotPassthrough:
    """ColumnTransformer([("c", OneHotEncoder(handle_unknown="ignore"), cat_cols), ("n", "passthrough", num_cols)])."""

    cat_cols: tuple[str, ...]
    categories: tuple[tuple[Any, ...], ...]
    num_cols: tuple[str, ...]

    def transform(self, X: pd.DataFrame) -> FloatArray:
        blocks = [np.column_stack([(X[col].to_numpy() == c) for c in cats]).astype(np.float64)
                  for col, cats in zip(self.cat_cols, self.categories, strict=True)]
        blocks.append(X[list(self.num_cols)].to_numpy(dtype=np.float64))
        return np.hstack(blocks)


@dataclass(frozen=True)
class Tree:
    """One regression tree as flat arrays (scikit-learn layout: leaves have left == -1)."""

    left: NDArray[np.int64]
    right: NDArray[np.int64]
    feature: NDArray[np.int64]
    threshold: FloatArray
    value: FloatArray
    missing_left: NDArray[np.bool_]

    def predict(self, X32: NDArray[np.float32]) -> FloatArray:
        node = np.zeros(X32.shape[0], dtype=np.int64)
        rows = np.arange(X32.shape[0])
        while True:
            internal = self.left[node] != -1
            if not internal.any():
                return self.value[node]
            x = X32[rows, np.maximum(self.feature[node], 0)].astype(np.float64)
            go_left = np.where(np.isnan(x), self.missing_left[node], x <= self.threshold[node])
            node = np.where(internal, np.where(go_left, self.left[node], self.right[node]), node)


@dataclass(frozen=True)
class TreeEnsemble:
    """GradientBoostingRegressor / Classifier inference: raw = init + learning_rate * sum of stage trees."""

    init_raw: FloatArray                      # one value per output column
    learning_rate: float
    stages: tuple[tuple[Tree, ...], ...]      # stages[i][k] = tree of output column k at stage i
    classes: NDArray[Any] | None = None       # None for a regressor

    @property
    def classes_(self) -> NDArray[Any] | None:
        return self.classes

    def raw(self, X: FloatArray) -> FloatArray:
        X32 = np.asarray(X, dtype=np.float32)
        out = np.tile(self.init_raw, (X32.shape[0], 1)).astype(np.float64)
        for stage in self.stages:
            for k, tree in enumerate(stage):
                out[:, k] += self.learning_rate * tree.predict(X32)
        return out

    def predict_proba(self, X: FloatArray) -> FloatArray:
        r = self.raw(X)
        if r.shape[1] == 1:
            p = 1.0 / (1.0 + np.exp(-r[:, 0]))
            return np.vstack((1.0 - p, p)).T
        e = np.exp(r - r.max(axis=1, keepdims=True))
        return np.asarray(e / e.sum(axis=1, keepdims=True), dtype=np.float64)

    def predict(self, X: FloatArray) -> NDArray[Any]:
        if self.classes is None:
            return self.raw(X)[:, 0]
        return self.classes[np.argmax(self.predict_proba(X), axis=1)]


class InferencePipeline:
    """Transform steps then a final estimator; mirrors the parts of sklearn.Pipeline the agents use."""

    def __init__(self, steps: list[tuple[str, Any]]) -> None:
        self.steps = steps
        self.calibrator_: Any = None

    @property
    def named_steps(self) -> dict[str, Any]:
        return dict(self.steps)

    @property
    def classes_(self) -> Any:
        return getattr(self.steps[-1][1], "classes_", None)

    def _features(self, X: Any) -> Any:
        for _, step in self.steps[:-1]:
            X = step.transform(X)
        return X

    def predict(self, X: Any) -> Any:
        return self.steps[-1][1].predict(self._features(X))

    def predict_proba(self, X: Any) -> Any:
        return self.steps[-1][1].predict_proba(self._features(X))
