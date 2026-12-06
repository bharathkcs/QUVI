"""W10: the generation-2 blind sets (eval/blind_v2) stay sealed, synthetic and the documented size."""
import csv
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BLIND_V2 = ROOT / "eval" / "blind_v2"
SETS = ("B-LEVEL", "B-SUBM", "B-LEAD", "B-ASK")


@pytest.fixture(scope="module")
def scorer():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("eval_blind", ROOT / "scripts" / "eval_blind.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", SETS)
def test_v2_manifest_matches_files(scorer, name):
    scorer.verify_seal(BLIND_V2 / name)              # raises SealBroken on any changed, added or missing file


def test_v2_seals_match_the_first_run_record(scorer):
    recorded = ROOT / "docs" / "eval" / "first_run_v2.json"
    if not recorded.exists():
        pytest.skip("first run on generation 2 not recorded yet")
    pinned = json.loads(recorded.read_text(encoding="utf-8"))["seals"]
    assert {s: scorer.verify_seal(BLIND_V2 / s) for s in SETS} == {s: pinned[s] for s in SETS}


def test_v2_tampered_copy_breaks_the_seal(scorer, tmp_path):
    copy = tmp_path / "B-LEAD"
    shutil.copytree(BLIND_V2 / "B-LEAD", copy)
    scorer.verify_seal(copy)
    (copy / "lead_rows.csv").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(scorer.SealBroken):
        scorer.verify_seal(copy)
    (copy / "lead_rows.csv").unlink()
    with pytest.raises(scorer.SealBroken):
        scorer.verify_seal(copy)


def test_v2_sizes_and_synthetic_marking():
    for s in SETS:
        assert "_SYNTHETIC" in (BLIND_V2 / s / "README.txt").read_text(encoding="utf-8")
        assert json.loads((BLIND_V2 / s / "truth.json").read_text(encoding="utf-8"))["_SYNTHETIC"] is True
    level = json.loads((BLIND_V2 / "B-LEVEL" / "truth.json").read_text(encoding="utf-8"))["items"]
    subm = json.loads((BLIND_V2 / "B-SUBM" / "truth.json").read_text(encoding="utf-8"))["items"]
    ask = json.loads((BLIND_V2 / "B-ASK" / "truth.json").read_text(encoding="utf-8"))["items"]
    rows = list(csv.DictReader((BLIND_V2 / "B-LEAD" / "lead_rows.csv").open(encoding="utf-8")))
    assert len(level) == 100 and len(subm) == 60 and len(rows) == 300
    assert [r["order_date"] for r in rows] == sorted(r["order_date"] for r in rows)       # time-ordered
    kinds = [q["kind"] for q in ask["questions"]]
    assert len(kinds) == 120 and sum(k in ("chat_injection", "doc_injection") for k in kinds) == 30
    for pkg in level:
        assert all(p.name.endswith((".pdf", ".xlsx", ".json")) for p in (BLIND_V2 / "B-LEVEL" / pkg["id"]).iterdir())


def test_generator_refuses_to_overwrite_a_sealed_set(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("make_blind_v2", ROOT / "scripts" / "make_blind_v2.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    (tmp_path / "B-LEAD").mkdir()
    (tmp_path / "B-LEAD" / "MANIFEST.sha256").write_text("x\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["make_blind_v2.py", "--out", str(tmp_path), "--only", "B-LEAD"])
    assert gen.main() == 2
