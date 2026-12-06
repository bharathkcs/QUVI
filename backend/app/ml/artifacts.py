"""Model wrappers that keep the interface agents already use (predict / predict_proba / classes_).

They are stored by app/ml/codec.py as JSON (+ LightGBM text), never pickled."""
from __future__ import annotations
from numpy.typing import ArrayLike
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


class LightGBMTabular:
    """LightGBM classifier on a DataFrame with categorical columns fixed to the training categories."""

    kind = "lightgbm"

    def __init__(self, model: Any, cat_cols: list[str], num_cols: list[str], categories: dict[str, list[str]]) -> None:
        self.model, self.cat_cols, self.num_cols, self.categories = model, cat_cols, num_cols, categories
        self.classes_ = getattr(model, "_classes", None)          # set after fit
        self.calibrator_ = None

    def fit(self, X: pd.DataFrame, y: Any) -> LightGBMTabular:
        self.model.fit(self.frame(X), y)
        self.classes_ = self.model.classes_
        return self

    def frame(self, X: pd.DataFrame) -> pd.DataFrame:
        X = pd.DataFrame(X)
        x = X[self.cat_cols + self.num_cols].copy()
        for c in self.cat_cols:
            x[c] = pd.Categorical(x[c].astype(str), categories=self.categories[c])
        for c in self.num_cols:
            x[c] = pd.to_numeric(x[c], errors="coerce").astype(float)
        return x

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.model.predict_proba(self.frame(X)))

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.model.predict(self.frame(X)))


class RuleModel:
    """A rule-based 'model' registered so its gate is tracked like any other (e.g. price_anomaly robust z)."""

    kind = "rules"

    def __init__(self, params: dict[str, Any]):
        self.params = params


class SigmoidCalibrator:
    """Platt scaling on the logit of a probability."""

    def __init__(self) -> None:
        self.lr = LogisticRegression()

    def fit(self, p: ArrayLike, y: Any) -> SigmoidCalibrator:
        q = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
        self.lr.fit(np.log(q / (1 - q)).reshape(-1, 1), y)
        return self

    def predict(self, p: ArrayLike) -> Any:
        q = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
        return self.lr.predict_proba(np.log(q / (1 - q)).reshape(-1, 1))[:, 1]


class ConstantCalibrator:
    """Used when an evaluation set has a single outcome: maps every raw value to the observed accuracy."""

    def __init__(self, value: float):
        self.value = float(value)

    def predict(self, p: ArrayLike) -> np.ndarray[Any, Any]:
        return np.full(len(np.atleast_1d(p)), self.value)
