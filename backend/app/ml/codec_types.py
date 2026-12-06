"""Per-type encoders and the allowlist of decoders for app/ml/codec.py (W7).

Each artifact class maps to one `__model__` tag. `decode_node` only dispatches through `_DECODERS`; an unknown
tag is an error, so a model file can never name a class or function to run."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

import numpy as np

from app.ml.artifacts import ConstantCalibrator, LightGBMTabular, RuleModel, SigmoidCalibrator
from app.ml.codec import MODEL_TAG, CodecError, EncodeContext, ReadBlob, decode_value, encode_value
from app.ml.inference import (BoosterClassifier, BoosterRegressor, InferencePipeline, IsotonicCalibrator, OneHotPassthrough,
                              Tree, TreeEnsemble)
from app.ml.lead_time_model import ConformalLeadTime, LightGBMLeadTime, SklearnLeadTime
from app.ml import codec_sklearn as sk

Node = dict[str, Any]
Encoder = Callable[[Any, EncodeContext], Node]
Decoder = Callable[[Node, ReadBlob], Any]
T = TypeVar("T")


def _node(tag: str, **fields: Any) -> Node:
    return {MODEL_TAG: tag, **fields}


def _with_calibrator(obj: Any, node: Node, ctx: EncodeContext) -> Node:
    cal = getattr(obj, "calibrator_", None)
    return node if cal is None else {**node, "calibrator": encode_node(cal, ctx)}


def _attach_calibrator(obj: T, node: Node, read: ReadBlob) -> T:
    if node.get("calibrator") is not None:
        object.__setattr__(obj, "calibrator_", decode_node(node["calibrator"], read))   # T is any artifact class
    return obj


# ------------------------------------------------------------------------------------------- calibrators, rules
def _enc_constant(o: ConstantCalibrator, _: EncodeContext) -> Node:
    return _node("constant_calibrator", value=float(o.value))


def _enc_isotonic(o: IsotonicCalibrator, _: EncodeContext) -> Node:
    return _node("isotonic", x=encode_value(o.x_thresholds), y=encode_value(o.y_thresholds))


def _enc_sigmoid(o: SigmoidCalibrator, ctx: EncodeContext) -> Node:
    return _node("sigmoid_calibrator", lr=encode_node(o.lr, ctx))


def _dec_sigmoid(n: Node, read: ReadBlob) -> SigmoidCalibrator:
    cal = SigmoidCalibrator()
    cal.lr = decode_node(n["lr"], read)
    return cal


def _enc_rule(o: RuleModel, _: EncodeContext) -> Node:
    return _node("rule_model", params=encode_value(o.params))


# ------------------------------------------------------------------------------------------- LightGBM
def _booster_text(o: Any) -> str:
    return str(o.booster_.model_to_string())


def _load_booster(n: Node, read: ReadBlob) -> Any:
    import lightgbm as lgb
    return lgb.Booster(model_str=read(str(n["booster"])))


def _enc_lgb_regressor(o: Any, ctx: EncodeContext) -> Node:
    return _node("lgb_regressor", booster=ctx.add_blob(_booster_text(o)))


def _enc_lgb_classifier(o: Any, ctx: EncodeContext) -> Node:
    return _node("lgb_classifier", booster=ctx.add_blob(_booster_text(o)), classes=encode_value(np.asarray(o.classes_)))


def _enc_tabular(o: LightGBMTabular, ctx: EncodeContext) -> Node:
    node = _node("lightgbm_tabular", model=encode_node(o.model, ctx), cat_cols=list(o.cat_cols), num_cols=list(o.num_cols),
                 categories=encode_value(o.categories), classes=encode_value(np.asarray(o.classes_)))
    return _with_calibrator(o, node, ctx)


def _dec_tabular(n: Node, read: ReadBlob) -> LightGBMTabular:
    w = LightGBMTabular(decode_node(n["model"], read), list(n["cat_cols"]), list(n["num_cols"]), decode_value(n["categories"]))
    w.classes_ = decode_value(n["classes"])
    return _attach_calibrator(w, n, read)


def _enc_lgb_lead_time(o: LightGBMLeadTime, ctx: EncodeContext) -> Node:
    return _node("lightgbm_lead_time", models=[[float(q), encode_node(m, ctx)] for q, m in o.models.items()],
                 categories=encode_value(o.categories), qhat=float(o.qhat), category_counts=encode_value(o.category_counts),
                 params=encode_value(o.params))


def _dec_lgb_lead_time(n: Node, read: ReadBlob) -> LightGBMLeadTime:
    models = {float(q): decode_node(m, read) for q, m in n["models"]}
    return LightGBMLeadTime(models, decode_value(n["categories"]), float(n["qhat"]), decode_value(n["category_counts"]),
                            decode_value(n["params"]))


def _enc_conformal(o: ConformalLeadTime, ctx: EncodeContext) -> Node:
    return _node("conformal_lead_time", model=encode_node(o.models[0.5], ctx), categories=encode_value(o.categories), lo=o.lo,
                 hi=o.hi, coverage_target=o.coverage_target, category_counts=encode_value(o.category_counts),
                 params=encode_value(o.params), group_bands=encode_value(o.group_bands))


def _dec_conformal(n: Node, read: ReadBlob) -> ConformalLeadTime:
    return ConformalLeadTime(decode_node(n["model"], read), decode_value(n["categories"]), float(n["lo"]), float(n["hi"]),
                             float(n["coverage_target"]), decode_value(n["category_counts"]), decode_value(n["params"]),
                             decode_value(n["group_bands"]) if "group_bands" in n else None)


def _enc_sk_lead_time(o: SklearnLeadTime, ctx: EncodeContext) -> Node:
    return _node("sklearn_lead_time", models=[[float(q), encode_node(m, ctx)] for q, m in o.models.items()], qhat=float(o.qhat),
                 category_counts=encode_value(o.category_counts))


def _dec_sk_lead_time(n: Node, read: ReadBlob) -> SklearnLeadTime:
    return SklearnLeadTime({float(q): decode_node(m, read) for q, m in n["models"]}, float(n["qhat"]),
                           decode_value(n["category_counts"]))


# ------------------------------------------------------------------------------------------- pipelines
def _enc_pipeline(o: Any, ctx: EncodeContext) -> Node:
    return _with_calibrator(o, _node("pipeline", steps=[[str(name), encode_node(step, ctx)] for name, step in o.steps]), ctx)


def _dec_pipeline(n: Node, read: ReadBlob) -> InferencePipeline:
    return _attach_calibrator(InferencePipeline([(str(name), decode_node(step, read)) for name, step in n["steps"]]), n, read)


def _enc_onehot(o: OneHotPassthrough, _: EncodeContext) -> Node:
    return _node("onehot_passthrough", cat_cols=list(o.cat_cols), categories=[encode_value(list(c)) for c in o.categories],
                 num_cols=list(o.num_cols))


def _dec_onehot(n: Node, _: ReadBlob) -> OneHotPassthrough:
    return OneHotPassthrough(tuple(n["cat_cols"]), tuple(tuple(decode_value(c)) for c in n["categories"]), tuple(n["num_cols"]))


def _enc_tree(t: Tree) -> Node:
    return {k: encode_value(getattr(t, k)) for k in ("left", "right", "feature", "threshold", "value", "missing_left")}


def _dec_tree(n: Node) -> Tree:
    return Tree(np.asarray(decode_value(n["left"]), np.int64), np.asarray(decode_value(n["right"]), np.int64),
                np.asarray(decode_value(n["feature"]), np.int64), np.asarray(decode_value(n["threshold"]), np.float64),
                np.asarray(decode_value(n["value"]), np.float64), np.asarray(decode_value(n["missing_left"]), np.bool_))


def _enc_ensemble(o: TreeEnsemble, _: EncodeContext) -> Node:
    return _node("tree_ensemble", init_raw=encode_value(o.init_raw), learning_rate=float(o.learning_rate),
                 stages=[[_enc_tree(t) for t in stage] for stage in o.stages],
                 classes=None if o.classes is None else encode_value(o.classes))


def _dec_ensemble(n: Node, _: ReadBlob) -> TreeEnsemble:
    classes = None if n.get("classes") is None else np.asarray(decode_value(n["classes"]))
    return TreeEnsemble(np.asarray(decode_value(n["init_raw"]), np.float64), float(n["learning_rate"]),
                        tuple(tuple(_dec_tree(t) for t in stage) for stage in n["stages"]), classes)


# ------------------------------------------------------------------------------------------- dispatch
def _encoder_for(obj: Any) -> Encoder | None:
    exact: dict[type, Encoder] = {
        ConstantCalibrator: _enc_constant, IsotonicCalibrator: _enc_isotonic, SigmoidCalibrator: _enc_sigmoid,
        RuleModel: _enc_rule, LightGBMTabular: _enc_tabular, ConformalLeadTime: _enc_conformal,
        LightGBMLeadTime: _enc_lgb_lead_time, SklearnLeadTime: _enc_sk_lead_time, InferencePipeline: _enc_pipeline,
        BoosterRegressor: _enc_lgb_regressor, BoosterClassifier: _enc_lgb_classifier, OneHotPassthrough: _enc_onehot,
        TreeEnsemble: _enc_ensemble,
    }
    if type(obj) in exact:
        return exact[type(obj)]
    if sk.is_logistic(obj):
        return lambda o, _: sk.encode_logistic(o)
    if sk.is_tfidf(obj):
        return lambda o, _: sk.encode_tfidf(o)
    converted = sk.to_inference(obj)
    if converted is None:
        return None
    return lambda _, ctx: encode_node(converted, ctx)


def encode_node(obj: Any, ctx: EncodeContext) -> Node:
    enc = _encoder_for(obj)
    if enc is None:
        raise CodecError(f"cannot serialise artifact of type {type(obj).__module__}.{type(obj).__qualname__}")
    node = enc(obj, ctx)
    if hasattr(obj, "calibrator_") and "calibrator" not in node and getattr(obj, "calibrator_", None) is not None:
        node = _with_calibrator(obj, node, ctx)
    return node


_DECODERS: dict[str, Decoder] = {
    "constant_calibrator": lambda n, _: ConstantCalibrator(float(n["value"])),
    "isotonic": lambda n, _: IsotonicCalibrator(decode_value(n["x"]), decode_value(n["y"])),
    "sigmoid_calibrator": _dec_sigmoid,
    "rule_model": lambda n, _: RuleModel(decode_value(n["params"])),
    "lgb_regressor": lambda n, read: BoosterRegressor(_load_booster(n, read)),
    "lgb_classifier": lambda n, read: BoosterClassifier(_load_booster(n, read), np.asarray(decode_value(n["classes"]))),
    "lightgbm_tabular": _dec_tabular,
    "lightgbm_lead_time": _dec_lgb_lead_time,
    "conformal_lead_time": _dec_conformal,
    "sklearn_lead_time": _dec_sk_lead_time,
    "pipeline": _dec_pipeline,
    "onehot_passthrough": _dec_onehot,
    "tree_ensemble": _dec_ensemble,
    "logistic_regression": lambda n, read: _attach_calibrator(sk.decode_logistic(n), n, read),
    "tfidf": lambda n, _: sk.decode_tfidf(n),
}


def decode_node(node: Any, read: ReadBlob) -> Any:
    if not isinstance(node, dict) or not isinstance(node.get(MODEL_TAG), str):
        raise CodecError("artifact node is missing its __model__ tag")
    dec = _DECODERS.get(node[MODEL_TAG])
    if dec is None:
        raise CodecError(f"unknown artifact type {node[MODEL_TAG]!r}")
    return dec(node, read)
