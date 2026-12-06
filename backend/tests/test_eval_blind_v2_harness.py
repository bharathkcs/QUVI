"""W10: harness regressions for scripts/eval_blind_v2.py (no real data, no LLM)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def h():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("eval_blind_v2", ROOT / "scripts" / "eval_blind_v2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pkg(tmp_path, category):
    (tmp_path / "package.json").write_text(json.dumps({"package_code": "P1", "category": category}), encoding="utf-8")
    return tmp_path


def test_level_kwargs_drops_unknown_category(h, tmp_path):
    kw = h._level_kwargs(_pkg(tmp_path, "UPS system"))
    assert "category" not in kw and kw["package_code"] == "P1"


def test_level_kwargs_keeps_known_category(h, tmp_path):
    kw = h._level_kwargs(_pkg(tmp_path, "switchgear"))
    assert kw["category"] == "switchgear"


def test_template_kind_and_split(h):
    assert h.template_kind("MV switchgear") == "native" and h.template_kind("Busway") == "fallback"
    rows = [{"package": "a", "ok": True, "got": "x", "scope_template": "native"},
            {"package": "b", "ok": False, "got": "y", "scope_template": "fallback"}]
    s = h.split_level(rows)
    assert s["native"]["winner_correct"] == 1 and s["fallback"]["wrong_winners"] == 1


def test_score_level_reports_ocr_cases_as_skipped(h, monkeypatch):
    truth = [{"id": "p1", "scenario": "s", "winner": "A", "ocr_required": True, "vendors": {}, "tie": False,
              "collusion_vendors": []},
             {"id": "p2", "scenario": "s", "winner": "A", "ocr_required": False, "vendors": {}, "tie": False,
              "collusion_vendors": []}]
    monkeypatch.setattr(h, "_truth", lambda name: truth)
    monkeypatch.setattr(h, "ocr_available", lambda: False)
    monkeypatch.setattr(h, "_run_level", lambda folder: {"recommended": {"vendor": "A"}, "vendors": []})
    monkeypatch.setattr(h, "_category", lambda folder: "Busway")
    r = h.score_level()
    assert r["skipped_ocr_unavailable"] == 1 and r["scored"] == 1 and r["winner_correct"] == 1
    assert r["by_scope_template"]["fallback"]["packages"] == 1


def test_first_run_is_never_overwritten(h, tmp_path, monkeypatch):
    monkeypatch.setattr(h, "OUT", tmp_path)
    (tmp_path / "FIRST_RUN_V2.md").write_text("x", encoding="utf-8")
    assert h.main_v2(True) == 2
