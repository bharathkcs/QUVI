"""scikit-learn / LightGBM training objects -> safe artifact nodes or inference objects (W7).

TF-IDF and logistic regression are rebuilt as the same scikit-learn classes from their fitted arrays; the
other estimators become the inference-only equivalents in app/ml/inference.py. Anything else is refused."""
from __future__ import annotations

from typing import Any

import numpy as np

from app.ml.codec import MODEL_TAG, CodecError, decode_value, encode_value
from app.ml.inference import BoosterClassifier, BoosterRegressor, InferencePipeline, IsotonicCalibrator, OneHotPassthrough, Tree, TreeEnsemble

Node = dict[str, Any]
_PLAIN = (type(None), bool, int, float, str, list, tuple)


def _plain_params(est: Any, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    params = {k: v for k, v in est.get_params(deep=False).items() if k not in drop}
    bad = sorted(k for k, v in params.items() if not isinstance(v, _PLAIN))
    if bad:
        raise CodecError(f"cannot serialise {type(est).__name__}: non-plain parameters {bad}")
    return {k: encode_value(v) for k, v in params.items()}


# ------------------------------------------------------------------------------------------- logistic regression
def is_logistic(obj: Any) -> bool:
    from sklearn.linear_model import LogisticRegression
    return type(obj) is LogisticRegression


def encode_logistic(lr: Any) -> Node:
    return {MODEL_TAG: "logistic_regression", "params": _plain_params(lr), "classes": encode_value(np.asarray(lr.classes_)),
            "coef": encode_value(np.asarray(lr.coef_, np.float64)), "intercept": encode_value(np.asarray(lr.intercept_, np.float64)),
            "n_features_in": int(lr.n_features_in_)}


def decode_logistic(n: Node) -> Any:
    from sklearn.linear_model import LogisticRegression
    lr = LogisticRegression(**decode_value(n["params"]))
    lr.classes_ = np.asarray(decode_value(n["classes"]))
    lr.coef_ = np.asarray(decode_value(n["coef"]), np.float64)
    lr.intercept_ = np.asarray(decode_value(n["intercept"]), np.float64)
    lr.n_features_in_ = int(n["n_features_in"])
    return lr


# ------------------------------------------------------------------------------------------- TF-IDF
def is_tfidf(obj: Any) -> bool:
    from sklearn.feature_extraction.text import TfidfVectorizer
    return type(obj) is TfidfVectorizer


def encode_tfidf(v: Any) -> Node:
    params = _plain_params(v, drop=("dtype",))
    return {MODEL_TAG: "tfidf", "params": params, "dtype": np.dtype(v.dtype).name,
            "vocabulary": {str(k): int(i) for k, i in v.vocabulary_.items()}, "idf": encode_value(np.asarray(v.idf_, np.float64))}


_TFIDF_SAFE = {"input": ("content",), "analyzer": ("word", "char", "char_wb"), "tokenizer": (None,), "preprocessor": (None,)}


def decode_tfidf(n: Node) -> Any:
    from sklearn.feature_extraction.text import TfidfVectorizer
    params = decode_value(n["params"])
    for key, allowed in _TFIDF_SAFE.items():                 # never read files or call code named by a model file
        if params.get(key) not in allowed:
            raise CodecError(f"tfidf parameter {key}={params.get(key)!r} is not allowed")
    params["ngram_range"] = tuple(params["ngram_range"])
    dtype = np.dtype(str(n["dtype"]))
    if dtype.kind != "f":
        raise CodecError(f"tfidf dtype {dtype} is not allowed")
    v = TfidfVectorizer(**params, dtype=dtype.type)
    v.vocabulary_ = {str(k): int(i) for k, i in n["vocabulary"].items()}
    v.idf_ = np.asarray(decode_value(n["idf"]), np.float64)
    return v


# ------------------------------------------------------------------------------------------- conversions
def _isotonic(iso: Any) -> IsotonicCalibrator:
    if iso.out_of_bounds != "clip":
        raise CodecError("cannot serialise an IsotonicRegression unless out_of_bounds='clip'")
    return IsotonicCalibrator(np.asarray(iso.X_thresholds_, np.float64), np.asarray(iso.y_thresholds_, np.float64))


def _onehot_passthrough(ct: Any) -> OneHotPassthrough:
    from sklearn.preprocessing import OneHotEncoder
    spec = [(name, trans, cols) for name, trans, cols in ct.transformers]
    fitted = {name: trans for name, trans, _ in ct.transformers_}
    ok = (len(spec) == 2 and spec[1][1] == "passthrough" and ct.remainder == "drop" and isinstance(fitted.get(spec[0][0]), OneHotEncoder)
          and fitted[spec[0][0]].handle_unknown == "ignore" and fitted[spec[0][0]].drop is None)
    if not ok:
        raise CodecError("only ColumnTransformer(OneHotEncoder(handle_unknown='ignore'), 'passthrough') can be serialised")
    enc = fitted[spec[0][0]]
    cats = tuple(tuple(np.asarray(c).tolist()) for c in enc.categories_)
    return OneHotPassthrough(tuple(spec[0][2]), cats, tuple(spec[1][2]))


def _tree(est: Any) -> Tree:
    t = est.tree_
    missing = getattr(t, "missing_go_to_left", np.zeros(t.node_count, np.uint8))
    return Tree(np.asarray(t.children_left, np.int64), np.asarray(t.children_right, np.int64), np.asarray(t.feature, np.int64),
                np.asarray(t.threshold, np.float64), np.asarray(t.value[:, 0, 0], np.float64), np.asarray(missing, np.bool_))


def _ensemble(gb: Any) -> TreeEnsemble:
    from sklearn.ensemble import GradientBoostingClassifier
    # the initial raw prediction of a fitted ensemble is a constant row (its init_ estimator ignores X)
    init = np.asarray(gb._raw_predict_init(np.zeros((1, gb.n_features_in_), np.float32))[0], np.float64)
    stages = tuple(tuple(_tree(e) for e in row) for row in gb.estimators_)
    classes = np.asarray(gb.classes_) if isinstance(gb, GradientBoostingClassifier) else None
    return TreeEnsemble(init, float(gb.learning_rate), stages, classes)


def _pipeline(p: Any) -> InferencePipeline:
    out = InferencePipeline([(str(name), step) for name, step in p.steps])
    out.calibrator_ = getattr(p, "calibrator_", None)
    return out


def to_inference(obj: Any) -> Any:
    """An inference-only equivalent of a supported training object, else None."""
    import lightgbm as lgb
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
    from sklearn.isotonic import IsotonicRegression
    from sklearn.pipeline import Pipeline
    if type(obj) is IsotonicRegression:
        return _isotonic(obj)
    if type(obj) is lgb.LGBMRegressor:
        return BoosterRegressor(obj.booster_)
    if type(obj) is lgb.LGBMClassifier:
        return BoosterClassifier(obj.booster_, np.asarray(obj.classes_))
    if type(obj) is Pipeline:
        return _pipeline(obj)
    if type(obj) is ColumnTransformer:
        return _onehot_passthrough(obj)
    if type(obj) in (GradientBoostingRegressor, GradientBoostingClassifier):
        return _ensemble(obj)
    return None
