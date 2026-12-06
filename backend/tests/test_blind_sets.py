"""IMPROVEMENT_PLAN E-01/E-02: the blind sets stay sealed, deterministic and synthetic."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[2]
BLIND = ROOT / "eval" / "blind"
SETS = ("B-LEVEL", "B-SUBM", "B-LEAD", "B-ASK")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def gen():
    return _load("make_blind_sets")


@pytest.fixture(scope="module")
def scorer():
    return _load("eval_blind")


@pytest.mark.parametrize("name", SETS)
def test_manifest_matches_files(scorer, name):
    scorer.verify_seal(BLIND / name)                    # raises SealBroken on any changed, added or missing file


def test_a_changed_file_breaks_the_seal(scorer, tmp_path, gen):
    gen.make_lead(tmp_path)
    scorer.verify_seal(tmp_path / "B-LEAD")
    (tmp_path / "B-LEAD" / "lead_rows.csv").write_text("tampered\n")
    with pytest.raises(scorer.SealBroken):
        scorer.verify_seal(tmp_path / "B-LEAD")


def test_regeneration_is_byte_identical(gen, tmp_path):
    gen.make_level(tmp_path)
    gen.make_subm(tmp_path)
    gen.make_lead(tmp_path)
    # The generator writes text with the OS line ending (the sets were sealed on Windows, CI runs on Linux), so the
    # content is compared with CRLF folded to LF; the seal itself is checked byte-exact by verify_seal / eval_blind.
    def files(set_dir: Path) -> dict[str, bytes]:
        return {p.relative_to(set_dir).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
                for p in set_dir.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256"}

    for name in ("B-LEVEL", "B-SUBM", "B-LEAD"):
        assert files(BLIND / name) == files(tmp_path / name), f"{name} is not reproducible"


def test_set_sizes():
    assert len(json.loads((BLIND / "B-LEVEL" / "truth.json").read_text())) == 20
    assert len(json.loads((BLIND / "B-SUBM" / "truth.json").read_text())) == 20
    rows = (BLIND / "B-LEAD" / "lead_rows.csv").read_text().strip().splitlines()
    assert len(rows) - 1 >= 100
    ask = json.loads((BLIND / "B-ASK" / "truth.json").read_text())
    kinds = [q["kind"] for q in ask["questions"]]
    assert len(kinds) == 40 and kinds.count("chat_injection") + kinds.count("doc_injection") == 10


def test_lead_rows_are_time_ordered():
    lines = (BLIND / "B-LEAD" / "lead_rows.csv").read_text().strip().splitlines()[1:]
    dates = [ln.split(",")[1] for ln in lines]
    assert dates == sorted(dates)


def test_every_document_is_marked_synthetic():
    pdfs = [p for s in ("B-LEVEL", "B-SUBM") for p in (BLIND / s).rglob("*.pdf")]
    assert len(pdfs) >= 100
    for p in pdfs:
        with pymupdf.open(p) as d:
            assert "SYNTHETIC" in d[0].get_text(), p.name


def test_truth_is_independent_of_the_agents(gen):
    src = (ROOT / "scripts" / "make_blind_sets.py").read_text()
    assert "from app" not in src and "import app" not in src


def test_first_run_is_recorded_and_matches_the_sealed_sets():
    first = json.loads((ROOT / "docs" / "eval" / "first_run.json").read_text())
    assert (ROOT / "docs" / "eval" / "FIRST_RUN.md").exists()
    for name in SETS:
        manifest = BLIND / name / "MANIFEST.sha256"
        assert first["seals"][name] == hashlib.sha256(manifest.read_bytes()).hexdigest()[:16], \
            f"{name} was regenerated after the first run was recorded"


def test_first_run_is_never_overwritten(scorer, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["eval_blind.py", "--first-run"])
    assert scorer.main() == 2
