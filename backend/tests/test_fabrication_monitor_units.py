"""No-fabrication guard (spec 12.2) and model monitoring (spec 13.5): behaviour on realistic inputs."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.ml import monitor, registry
from app.trust import fabrication

CORPUS = ("Quotation from Apex Pumps Pvt Ltd for model APX-200/HV, certified to IS 12615. "
          "Visit https://apexpumps.example/datasheet for details. Total price Rs. 1,25,000.")


# ------------------------------------------------------------------ fabrication
def test_entity_supported_accepts_exact_and_near_exact_text() -> None:
    assert fabrication.entity_supported("Apex Pumps Pvt Ltd", CORPUS)
    assert fabrication.entity_supported("apex-pumps pvt ltd", CORPUS)           # normalisation ignores case and separators
    assert fabrication.entity_supported("   ", CORPUS)                          # nothing to support


def test_entity_supported_rejects_a_name_that_is_not_in_the_inputs() -> None:
    assert not fabrication.entity_supported("Zenith Valves Corporation", CORPUS)


def test_check_fields_blocks_only_unsupported_entity_fields(caplog: pytest.LogCaptureFixture) -> None:
    fields = {"vendor_name": "Apex Pumps Pvt Ltd", "manufacturer": "Imaginary Works", "notes": "not an entity", "tax_id": "", "url": 7}

    with caplog.at_level(logging.WARNING, logger="trust.fabrication"):
        rep = fabrication.check_fields(fields, CORPUS)

    assert not rep.ok
    assert rep.blocked == [{"field": "manufacturer", "value": "Imaginary Works", "code": "FABRICATION_BLOCKED"}]
    assert "FABRICATION_BLOCKED" in caplog.text


def test_check_fields_is_ok_when_everything_is_supported() -> None:
    assert fabrication.check_fields({"vendor_name": "Apex Pumps", "model_number": "APX-200/HV"}, CORPUS).ok


def test_unsupported_tokens_flags_invented_model_numbers_urls_and_amounts() -> None:
    text = "We offer ZX-9000 at https://evil.example/x for Rs. 9,99,999."

    bad = fabrication.unsupported_tokens(text, CORPUS)

    assert "ZX-9000" in bad and "https://evil.example/x" in bad
    assert any("9,99,999" in b for b in bad)


def test_unsupported_tokens_passes_supported_tokens_and_plain_numbers() -> None:
    text = "Model APX-200/HV is at https://apexpumps.example/datasheet. Price Rs. 1,25,000. Ref 2024-05-01."

    assert fabrication.unsupported_tokens(text, CORPUS) == []


def test_unsupported_tokens_deduplicates_repeats() -> None:
    assert fabrication.unsupported_tokens("ZX-9000 and again ZX-9000", CORPUS) == ["ZX-9000"]


def test_guard_text_drops_only_the_sentences_with_fabricated_tokens(caplog: pytest.LogCaptureFixture) -> None:
    text = "Apex offers APX-200/HV. They also sell ZX-9000. Delivery is prompt."

    with caplog.at_level(logging.WARNING, logger="trust.fabrication"):
        kept, rep = fabrication.guard_text(text, CORPUS)

    assert kept == "Apex offers APX-200/HV. Delivery is prompt."
    assert [b["value"] for b in rep.blocked] == ["ZX-9000"]
    assert rep.blocked[0]["sentence"] == "They also sell ZX-9000."


def test_guard_text_of_clean_text_is_unchanged_and_ok() -> None:
    kept, rep = fabrication.guard_text("All good here.", CORPUS)

    assert kept == "All good here." and rep.ok


# ------------------------------------------------------------------ monitor: drift
def test_psi_is_zero_for_empty_or_constant_matching_input() -> None:
    assert monitor.psi([], [1, 2]) == 0.0
    assert monitor.psi([1, 2], [float("nan")]) == 0.0
    assert monitor.psi([5, 5, 5], [5, 5]) == 0.0


def test_psi_is_infinite_when_a_constant_feature_moves() -> None:
    assert monitor.psi([5, 5, 5], [6, 6]) == float("inf")


def test_drift_level_thresholds() -> None:
    assert [monitor.drift_level(v) for v in (0.0, 0.1, 0.24, 0.25, 3.0)] == ["ok", "warn", "warn", "alert", "alert"]


def test_feature_drift_reports_only_shared_columns() -> None:
    rng = np.random.default_rng(1)
    train = {"a": rng.normal(0, 1, 2000), "b": rng.normal(0, 1, 2000), "only_train": [1, 2]}
    live = {"a": rng.normal(0, 1, 2000), "b": rng.normal(3, 1, 2000)}

    out = monitor.feature_drift(train, live, ["a", "b", "only_train", "ghost"])

    assert set(out) == {"a", "b"}
    assert out["a"]["level"] == "ok" and out["b"]["level"] == "alert"


# ------------------------------------------------------------------ monitor: live gates
def _binary_cases(n: int, pos: Any, neg: Any, wrong_every: int = 0) -> list[dict[str, Any]]:
    cases = []
    for i in range(n):
        actual = pos if i % 2 == 0 else neg
        predicted = actual
        if wrong_every and i % wrong_every == 0:
            predicted = neg if actual == pos else pos
        cases.append({"predicted": predicted, "actual": actual})
    return cases


def test_lead_time_gate_checks_interval_coverage_and_p50_accuracy() -> None:
    good = [{"p10": 50, "p50": 60, "p90": 70, "actual": 60 + (10 if i % 5 == 0 else 0) } for i in range(50)]
    overconfident = [{"p10": 59, "p50": 60, "p90": 61, "actual": 60 if i % 2 == 0 else 100} for i in range(50)]

    assert monitor.live_gates("lead_time", good)["P50 within 20% >= 0.80"] is True
    assert monitor.live_gates("lead_time", overconfident)["coverage in [0.75,0.88]"] is False


def test_vendor_risk_gate_passes_for_a_perfect_model_and_fails_for_a_blind_one() -> None:
    perfect = _binary_cases(50, "HIGH_RISK", "LOW_RISK")
    blind = [{"predicted": "LOW_RISK", "actual": "HIGH_RISK" if i % 2 == 0 else "LOW_RISK"} for i in range(50)]

    assert all(monitor.live_gates("vendor_risk_rank", perfect).values())
    assert monitor.live_gates("vendor_risk_rank", blind)["HIGH_RISK recall >= 0.90"] is False


def test_price_anomaly_and_item_matcher_gates() -> None:
    assert all(monitor.live_gates("price_anomaly", _binary_cases(50, 1, 0)).values())
    assert monitor.live_gates("item_matcher", _binary_cases(50, 1, 0)) == {"F1 >= 0.90": True}
    assert monitor.live_gates("item_matcher", [{"predicted": 0, "actual": 1}] * 50) == {"F1 >= 0.90": False}


def test_event_severity_gate_allows_one_step_of_error() -> None:
    near = [{"predicted": 3, "actual": 4}] * 50
    far = [{"predicted": 1, "actual": 5}] * 50

    assert monitor.live_gates("event_severity", near) == {"within 1 >= 0.85": True}
    assert monitor.live_gates("event_severity", far) == {"within 1 >= 0.85": False}


def test_clause_gate_needs_macro_f1_and_exclusion_recall() -> None:
    labels = ["EXCLUSION", "PAYMENT", "LIABILITY"]
    perfect = [{"predicted": labels[i % 3], "actual": labels[i % 3]} for i in range(60)]
    missed = [{"predicted": "PAYMENT", "actual": labels[i % 3]} for i in range(60)]

    assert all(monitor.live_gates("clause_classifier", perfect).values())
    assert monitor.live_gates("clause_classifier", missed)["EXCLUSION recall >= 0.90"] is False


def test_live_gates_only_look_at_the_last_window() -> None:
    old_bad = [{"predicted": 0, "actual": 1}] * 100
    recent_good = _binary_cases(monitor.WINDOW, 1, 0)

    assert monitor.live_gates("item_matcher", old_bad + recent_good) == {"F1 >= 0.90": True}


# ------------------------------------------------------------------ monitor: deactivation and banners
@pytest.fixture
def model_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "model_registry_dir", str(tmp_path))
    monkeypatch.setattr(registry, "upsert_row", lambda card: None)       # the ml_models table is not under test here
    registry._CACHE.clear()
    return tmp_path


def _card(root: Path, name: str, **card: Any) -> None:
    d = root / name
    (d / "1.0.0").mkdir(parents=True, exist_ok=True)
    body = {"version": "1.0.0", **card}
    for p in (d / "model_card.json", d / "1.0.0" / "model_card.json"):
        p.write_text(json.dumps(body), encoding="utf-8")


def test_check_without_enough_cases_decides_nothing(model_dir: Path) -> None:
    out = monitor.check_and_deactivate("item_matcher", _binary_cases(10, 1, 0))

    assert out == {"model": "item_matcher", "checked": False, "n": 10, "reason": "needs 50 labelled cases"}


def test_check_with_passing_gates_keeps_the_model_on(model_dir: Path) -> None:
    _card(model_dir, "item_matcher", active=True, passed_gate=True)

    out = monitor.check_and_deactivate("item_matcher", _binary_cases(50, 1, 0))

    assert out["checked"] is True and out["deactivated"] is False and "reason" not in out
    assert registry.current_card("item_matcher")["active"] is True


def test_check_with_failing_gates_switches_an_active_model_off_with_a_reason(model_dir: Path) -> None:
    _card(model_dir, "item_matcher", active=True, passed_gate=True)

    out = monitor.check_and_deactivate("item_matcher", [{"predicted": 0, "actual": 1}] * 50)

    assert out["deactivated"] is True and "F1 >= 0.90" in out["reason"]
    card = registry.current_card("item_matcher")
    assert card["active"] is False and "F1 >= 0.90" in card["deactivated_reason"]


def test_check_with_failing_gates_on_an_already_inactive_model_only_reports(model_dir: Path) -> None:
    _card(model_dir, "item_matcher", active=False, passed_gate=True)

    out = monitor.check_and_deactivate("item_matcher", [{"predicted": 0, "actual": 1}] * 50)

    assert out["deactivated"] is False and out["reason"].startswith("Live check on the last 50")


def test_banners_are_empty_when_the_registry_directory_is_missing(model_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "model_registry_dir", str(model_dir / "absent"))

    assert monitor.model_banners() == []


def test_banners_explain_each_reason_a_model_is_not_in_use(model_dir: Path) -> None:
    _card(model_dir, "a_ok", active=True, passed_gate=True)
    _card(model_dir, "b_switched", active=False, passed_gate=True, deactivated_reason="Live check failed.")
    _card(model_dir, "c_gate", active=False, passed_gate=False, gates={"F1 >= 0.90": False, "recall": True})
    _card(model_dir, "d_gate_unknown", active=False, passed_gate=False)
    _card(model_dir, "e_admin", active=False, passed_gate=True)
    (model_dir / "f_broken").mkdir()
    (model_dir / "f_broken" / "model_card.json").write_text("{nope", encoding="utf-8")

    banners = {b["model"]: b for b in monitor.model_banners()}

    assert "a_ok" not in banners
    assert "switched off: Live check failed." in banners["b_switched"]["message"]
    assert "(F1 >= 0.90)" in banners["c_gate"]["message"]
    assert "see model card" in banners["d_gate_unknown"]["message"]
    assert "switched off by an administrator" in banners["e_admin"]["message"]
    assert banners["f_broken"]["level"] == "error" and "cannot be read" in banners["f_broken"]["message"]
    assert banners["e_admin"]["level"] == "warning" and banners["e_admin"]["version"] == "1.0.0"
