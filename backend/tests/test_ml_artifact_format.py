"""W7: ML artifacts are stored as JSON + LightGBM text with a SHA-256 manifest; pickle is gone.

Every model type the training code produces is round-tripped through the safe format and must predict the
same numbers (within 1e-9) as the in-memory object it came from. A tampered or unknown artifact is refused
and the agents fall back to their rules path."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from app.config import REPO_ROOT, get_settings
from app.ml import artifact_store, codec, registry
from app.ml.artifacts import ConstantCalibrator, LightGBMTabular, RuleModel, SigmoidCalibrator
from app.ml.lead_time_model import LT_CAT, LT_NUM, ConformalLeadTime, LightGBMLeadTime, SklearnLeadTime

TOL = 1e-9
RNG = np.random.default_rng(7)


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_REGISTRY_DIR", str(tmp_path / "models"))
    get_settings.cache_clear()
    registry._CACHE.clear()
    yield tmp_path / "models"
    get_settings.cache_clear()
    registry._CACHE.clear()


def _roundtrip(obj, tmp_path: Path):
    artifact_store.write_artifact(tmp_path / "a", obj)
    return artifact_store.read_artifact(tmp_path / "a")


def _close(a, b) -> bool:
    return np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=0, atol=TOL)


def _lt_frame(n: int = 160) -> pd.DataFrame:
    cats = {"category": ["MV switchgear", "Transformer", "Cable"], "rating_class": ["11kV", "33kV"],
            "manufacturer_region": ["India", "Europe", "East Asia"], "customization": ["standard", "configured"],
            "order_quarter": ["2025Q1", "2025Q2", "2025Q3"]}
    df = pd.DataFrame({c: RNG.choice(v, n) for c, v in cats.items()})
    for c in LT_NUM:
        df[c] = RNG.uniform(1, 60, n)
    df["target"] = np.log(RNG.uniform(0.8, 1.4, n))
    return df


# ------------------------------------------------------------------ round trips per artifact type
def test_constant_and_isotonic_calibrators_roundtrip(tmp_path):
    p = RNG.uniform(0, 1, 200)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(p, (p + RNG.normal(0, .2, 200)) > .5)
    probe = np.r_[-0.5, p, 1.5]
    assert _close(_roundtrip(iso, tmp_path).predict(probe), iso.predict(probe))
    const = _roundtrip(ConstantCalibrator(0.75), tmp_path / "c")
    assert list(const.predict([0.1, 0.9])) == [0.75, 0.75]


def test_text_pipeline_with_calibrator_roundtrip(tmp_path):
    texts = [f"price {w} delivery {i % 5} weeks clause {w}" for i, w in enumerate(["alpha", "beta", "gamma", "delta"] * 15)]
    labels = [i % 3 for i in range(len(texts))]
    m = Pipeline([("t", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)), ("l", LogisticRegression(max_iter=500))]).fit(texts, labels)
    m.calibrator_ = IsotonicRegression(out_of_bounds="clip").fit([0.1, 0.5, 0.9], [0, 1, 1])
    back = _roundtrip(m, tmp_path)
    probe = texts[:7] + ["unseen words entirely", "delivery alpha weeks"]
    assert _close(back.predict_proba(probe), m.predict_proba(probe))
    assert list(back.predict(probe)) == list(m.predict(probe)) and list(back.classes_) == list(m.classes_)
    assert _close(back.calibrator_.predict([0.3]), m.calibrator_.predict([0.3]))


def test_binary_logistic_regression_roundtrip(tmp_path):
    X = RNG.uniform(0, 1, (120, 5))
    lr = LogisticRegression(max_iter=1000).fit(X, X[:, 0] + X[:, 1] > 1)
    assert _close(_roundtrip(lr, tmp_path).predict_proba(X), lr.predict_proba(X))


def test_lightgbm_tabular_with_sigmoid_calibrator_roundtrip(tmp_path):
    import lightgbm as lgb
    df = _lt_frame()
    y = np.where(df.quantity > 40, "HIGH_RISK", np.where(df.quantity > 20, "REVIEW", "LOW"))
    cats = {c: sorted(df[c].astype(str).unique()) for c in LT_CAT}
    w = LightGBMTabular(lgb.LGBMClassifier(n_estimators=20, min_child_samples=5, verbose=-1, deterministic=True, force_col_wise=True),
                        LT_CAT, LT_NUM, cats).fit(df, y)
    w.calibrator_ = SigmoidCalibrator().fit(RNG.uniform(0, 1, 50), RNG.integers(0, 2, 50))
    back = _roundtrip(w, tmp_path)
    probe = pd.concat([df.head(20), df.head(2).assign(category="Never seen")])
    assert _close(back.predict_proba(probe), w.predict_proba(probe)) and list(back.predict(probe)) == list(w.predict(probe))
    assert list(back.classes_) == list(w.classes_) and _close(back.calibrator_.predict([0.4]), w.calibrator_.predict([0.4]))


def _lgb_lead_time(df):
    import lightgbm as lgb
    cats = {c: sorted(df[c].astype(str).unique()) for c in LT_CAT}
    shell = LightGBMLeadTime({}, cats, 0.0, {}, {})
    models = {q: lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=30, min_child_samples=5, verbose=-1,
                                   deterministic=True, force_col_wise=True).fit(shell.frame(df), df.target) for q in (0.1, 0.5, 0.9)}
    return models, cats


def test_lightgbm_and_conformal_lead_time_roundtrip(tmp_path):
    df = _lt_frame()
    models, cats = _lgb_lead_time(df)
    lg = LightGBMLeadTime(models, cats, 0.031, {"Cable": 10}, {"val_pinball": {0.1: 0.02}, "chosen": {"0.5": {"num_leaves": 7}}})
    back = _roundtrip(lg, tmp_path)
    for q, v in lg.predict_quantiles(df).items():
        assert _close(back.predict_quantiles(df)[q], v)
    assert _close([list(r.values()) for r in back.contributions(df.head(3))], [list(r.values()) for r in lg.contributions(df.head(3))])
    assert back.qhat == lg.qhat and back.category_counts == lg.category_counts and back.params == lg.params
    cf = ConformalLeadTime(models[0.5], cats, -0.2, 0.25, 0.8, {"Cable": 10}, {"n": 1})
    cback = _roundtrip(cf, tmp_path / "cf")
    assert type(cback) is ConformalLeadTime and (cback.lo, cback.hi, cback.coverage_target) == (-0.2, 0.25, 0.8)
    for q, v in cf.predict_quantiles(df).items():
        assert _close(cback.predict_quantiles(df)[q], v)


def test_sklearn_gradient_boosting_pipelines_roundtrip(tmp_path):
    df = _lt_frame()
    pre = ColumnTransformer([("c", OneHotEncoder(handle_unknown="ignore"), LT_CAT), ("n", "passthrough", LT_NUM)])
    models = {q: Pipeline([("p", pre), ("g", GradientBoostingRegressor(loss="quantile", alpha=q, n_estimators=25, max_depth=2,
                                                                         random_state=0))]).fit(df, df.target) for q in (0.1, 0.5, 0.9)}
    sk = SklearnLeadTime(models, 0.05, {"Cable": 3})
    probe = pd.concat([df, df.head(3).assign(category="Never seen")])
    back = _roundtrip(sk, tmp_path)
    for q, v in sk.predict_quantiles(probe).items():
        assert _close(back.predict_quantiles(probe)[q], v)
    y = np.where(df.quantity > 40, "HIGH_RISK", np.where(df.quantity > 20, "REVIEW", "LOW"))
    clf = Pipeline([("p", pre), ("g", GradientBoostingClassifier(n_estimators=20, max_depth=3, random_state=0))]).fit(df, y)
    clf.calibrator_ = IsotonicRegression(out_of_bounds="clip").fit([0.1, 0.9], [0, 1])
    cb = _roundtrip(clf, tmp_path / "clf")
    assert _close(cb.predict_proba(probe), clf.predict_proba(probe)) and list(cb.predict(probe)) == list(clf.predict(probe))
    assert list(cb.classes_) == list(clf.classes_)
    yb = df.quantity > 30
    binary = Pipeline([("p", pre), ("g", GradientBoostingClassifier(n_estimators=15, random_state=0))]).fit(df, yb)
    assert _close(_roundtrip(binary, tmp_path / "bin").predict_proba(probe), binary.predict_proba(probe))


def test_rule_model_roundtrip(tmp_path):
    assert _roundtrip(RuleModel({"z_threshold": 3.5, "quantity_rule": True}), tmp_path).params == {"z_threshold": 3.5, "quantity_rule": True}


# ------------------------------------------------------------------ the format is safe and verified
def test_artifact_files_are_json_and_text_with_a_manifest(tmp_path):
    df = _lt_frame()
    models, cats = _lgb_lead_time(df)
    artifact_store.write_artifact(tmp_path, LightGBMLeadTime(models, cats, 0.0, {}, {}))
    manifest = json.loads((tmp_path / artifact_store.MANIFEST).read_text())
    assert manifest["format"] == artifact_store.FORMAT and set(manifest["files"]) >= {artifact_store.MODEL_FILE}
    for fname, meta in manifest["files"].items():
        assert re.fullmatch(r"[0-9a-f]{64}", meta["sha256"]) and (tmp_path / fname).read_text(encoding="utf-8")
    assert not list(tmp_path.glob("*.pkl"))


def test_tampered_artifact_is_refused(tmp_path):
    artifact_store.write_artifact(tmp_path, RuleModel({"z": 1}))
    p = tmp_path / artifact_store.MODEL_FILE
    p.write_text(p.read_text(encoding="utf-8").replace('"z":1', '"z":2'), encoding="utf-8")
    with pytest.raises(artifact_store.ArtifactError, match="SHA-256"):
        artifact_store.read_artifact(tmp_path)


def test_missing_manifest_or_unknown_type_is_refused(tmp_path):
    artifact_store.write_artifact(tmp_path, RuleModel({}))
    (tmp_path / artifact_store.MANIFEST).unlink()
    with pytest.raises(artifact_store.ArtifactError, match="manifest"):
        artifact_store.read_artifact(tmp_path)
    with pytest.raises(codec.CodecError, match="unknown artifact type"):
        codec.decode({"format_version": codec.FORMAT_VERSION, "root": {codec.MODEL_TAG: "os.system", "args": ["x"]}}, lambda name: "")


def test_manifest_cannot_point_outside_the_artifact_dir(tmp_path):
    artifact_store.write_artifact(tmp_path / "a", RuleModel({}))
    m = json.loads((tmp_path / "a" / artifact_store.MANIFEST).read_text())
    m["files"]["../outside.txt"] = {"sha256": "0" * 64, "bytes": 0}
    (tmp_path / "a" / artifact_store.MANIFEST).write_text(json.dumps(m))
    with pytest.raises(artifact_store.ArtifactError, match="file name"):
        artifact_store.read_artifact(tmp_path / "a")


def test_unsupported_object_is_rejected_at_save_time(tmp_path):
    with pytest.raises(codec.CodecError, match="cannot serialise"):
        artifact_store.write_artifact(tmp_path, object())


def test_registry_saves_json_and_tampering_disables_the_model(reg):
    card = {"task": "t", "algorithm": "rules", "metrics": {}, "gates": {"ok": True}, "passed_gate": True, "features": [],
            "data_hash": "x", "limitations": "test", "baseline": "none"}
    saved = registry.save("t_json", "1.0.0", RuleModel({"z": 3.5}), card)
    assert saved["artifact_key"] == "t_json/1.0.0/model.json" and re.fullmatch(r"[0-9a-f]{64}", saved["artifact_sha256"])
    assert (reg / "t_json/model.json").exists() and (reg / "t_json/manifest.json").exists() and not list(reg.rglob("*.pkl"))
    model, _ = registry.load_model("t_json")
    assert model.params == {"z": 3.5}
    (reg / "t_json/model.json").write_text('{"tampered": true}', encoding="utf-8")
    registry._CACHE.clear()
    model, card2 = registry.load_model("t_json")
    assert model is None and card2["version"] == "1.0.0"


def test_set_current_switches_every_artifact_file(reg):
    card = {"task": "t", "algorithm": "a", "metrics": {}, "gates": {}, "passed_gate": True, "features": [], "data_hash": "x",
            "limitations": "t", "baseline": "n"}
    registry.save("t_sw", "1.0.0", RuleModel({"v": 1}), card)
    registry.save("t_sw", "2.0.0", ConstantCalibrator(0.5), card)
    assert registry.load_artifact("t_sw").value == 0.5
    registry.set_current("t_sw", "1.0.0")
    assert registry.load_artifact("t_sw").params == {"v": 1} and registry.current_card("t_sw")["version"] == "1.0.0"
    assert registry.load_artifact("t_sw", "2.0.0").value == 0.5


# ------------------------------------------------------------------ the repository is pickle-free
def test_no_pickle_in_app_or_scripts():
    roots = [REPO_ROOT / "backend" / "app", REPO_ROOT / "scripts", REPO_ROOT / "backend" / "scripts"]
    offenders = [str(p.relative_to(REPO_ROOT)) for root in roots if root.exists() for p in root.rglob("*.py")
                 if re.search(r"^\s*(import|from)\s+(pickle|joblib|dill|cloudpickle)\b|pickle\.(load|dump)", p.read_text(encoding="utf-8"), re.M)]
    assert offenders == []


def test_repo_models_have_no_pickles_and_current_artifacts_verify():
    models = REPO_ROOT / "models"
    if not models.exists():
        pytest.skip("no trained models in this checkout")
    assert not list(models.rglob("*.pkl"))
    for d in sorted(p for p in models.iterdir() if (p / "model_card.json").exists()):
        assert (d / artifact_store.MANIFEST).exists(), d.name
        assert artifact_store.read_artifact(d) is not None, d.name


def test_card_hash_pins_the_artifact_even_if_the_manifest_is_rewritten(reg):
    card = {"task": "t", "algorithm": "a", "metrics": {}, "gates": {}, "passed_gate": True, "features": [], "data_hash": "x",
            "limitations": "t", "baseline": "n"}
    registry.save("t_pin", "1.0.0", RuleModel({"z": 1}), card)
    artifact_store.write_artifact(reg / "t_pin", RuleModel({"z": 999}))      # consistent manifest, different model
    registry._CACHE.clear()
    assert registry.load_model("t_pin")[0] is None


def test_tfidf_cannot_be_told_to_read_files(tmp_path):
    texts = ["alpha beta", "beta gamma", "gamma alpha"]
    m = Pipeline([("t", TfidfVectorizer()), ("l", LogisticRegression())]).fit(texts, [0, 1, 0])
    artifact_store.write_artifact(tmp_path, m)
    doc = json.loads((tmp_path / artifact_store.MODEL_FILE).read_text(encoding="utf-8"))
    doc["root"]["steps"][0][1]["params"]["input"] = "filename"
    with pytest.raises(codec.CodecError, match="not allowed"):
        codec.decode(doc, lambda name: "")


def test_set_current_refuses_a_tampered_version(reg):
    card = {"task": "t", "algorithm": "a", "metrics": {}, "gates": {}, "passed_gate": True, "features": [], "data_hash": "x",
            "limitations": "t", "baseline": "n"}
    registry.save("t_bad", "1.0.0", RuleModel({"v": 1}), card)
    registry.save("t_bad", "2.0.0", RuleModel({"v": 2}), card)
    (reg / "t_bad/1.0.0/model.json").write_text("{}", encoding="utf-8")
    with pytest.raises(artifact_store.ArtifactError):
        registry.set_current("t_bad", "1.0.0")
    assert registry.load_artifact("t_bad").params == {"v": 2}


def test_missing_or_stale_card_hashes_refuse_the_load(reg):
    card = {"task": "t", "algorithm": "rules", "metrics": {}, "gates": {"ok": True}, "passed_gate": True, "features": [],
            "data_hash": "x", "limitations": "test", "baseline": "none"}
    registry.save("t_pin", "1.0.0", RuleModel({"z": 1.0}), card)
    cp = reg / "t_pin/model_card.json"
    good = json.loads(cp.read_text(encoding="utf-8"))
    assert registry.load_model("t_pin")[0] is not None
    for drop in ("artifact_sha256", "manifest_sha256"):
        registry._CACHE.clear()
        cp.write_text(json.dumps({k: v for k, v in good.items() if k != drop}), encoding="utf-8")
        assert registry.load_model("t_pin")[0] is None
    registry._CACHE.clear()
    cp.write_text(json.dumps(good), encoding="utf-8")
    mp = reg / "t_pin/manifest.json"
    mp.write_text(mp.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert registry.load_model("t_pin")[0] is None
