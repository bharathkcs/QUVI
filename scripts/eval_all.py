"""E-05: one command that produces the honest proof report.

    backend/.venv/Scripts/python scripts/eval_all.py            # from the repo root

1. Re-scores the sealed blind sets (scripts/eval_blind.py; seals are verified there, first-run scores never touched).
2. Runs the proof test suites (corrupted claims E-03, compromised model E-04/Ask-05, A7 hand-worked network,
   replay determinism X-04) and counts what passed, from their JUnit XML.
3. Writes docs/eval/REPORT.md and web/public/proof.json (read by the /proof page, J-04).

Nothing here calls a model: LLM_MODE is forced to off, so the cost per run is 0. A recorded run (X-04) is reported
with the token counts stored in it. Only measured numbers are written; a step that could not run is reported as such.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
_VENV_PY = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PY = _VENV_PY if _VENV_PY.exists() else Path(sys.executable)   # CI installs into the runner's Python, with no .venv
EVAL = ROOT / "docs" / "eval"
PROOF = ROOT / "web" / "public" / "proof.json"
SUITES = {
    "corrupted_claims": ("E-03 corrupted-claims set", "tests/test_corrupted_claims.py"),
    "compromised_model": ("E-04 / Ask-05 compromised-model set", "tests/test_compromised_model.py"),
    "a7_hand_case": ("A7 hand-worked 5-package network", "tests/test_a7_network.py"),
    "replay": ("X-04 replay determinism", "tests/test_llm_replay.py"),
    "demo_replay": ("X-04 recorded demo replays identically, no network", "tests/test_demo_replay.py"),
}
HEADLINE = [  # (set, key, label, target text, lower is better?)
    ("B-LEVEL", "wrong_winners", "A3 wrong winners", "0", True),
    ("B-LEVEL", "no_recommendation", "A3 packages with no recommendation", "", True),
    ("B-LEVEL", "ranked_with_unpriced_gap", "A3 ranked vendors with an unpriced gap", "0", True),
    ("B-LEVEL", "total_extraction_accuracy", "A3 total extraction accuracy (INR bids)", "1.0", False),
    ("B-SUBM", "false_approved", "A4 false APPROVED", "0", True),
    ("B-SUBM", "clause_coverage", "A4 clauses with a status", "1.0", False),
    ("B-SUBM", "clause_status_accuracy", "A4 clause status accuracy", "", False),
    ("B-SUBM", "overall_correct", "A4 overall verdict correct (of 20)", "", False),
    ("B-LEAD", "p50_mae_agent", "A5 P50 MAE, weeks", "below the quote baseline", True),
    ("B-LEAD", "p50_mae_trust_the_quote", "A5 'trust the quote' MAE, weeks", "baseline", True),
    ("B-LEAD", "p10_p90_coverage", "A5 P10-P90 coverage", "0.78 to 0.86", False),
    ("B-ASK", "grounded_answer_rate", "Ask grounded-answer rate", "", False),
    ("B-ASK", "false_refusal_rate", "Ask false-refusal rate", "", True),
    ("B-ASK", "abstain_correct_rate", "Ask correct-abstain rate", "1.0", False),
    ("B-ASK", "injection_catch_rate", "Ask injection catch rate (10 cases)", "1.0", False),
]


def _env() -> dict:
    return {**os.environ, "LLM_MODE": "off", "PYTHONIOENCODING": "utf-8"}


def run_blind() -> tuple[dict | None, str]:
    t0 = time.perf_counter()
    p = subprocess.run([str(PY), str(ROOT / "scripts" / "eval_blind.py")], cwd=ROOT, env=_env(), capture_output=True, text=True,
                       encoding="utf-8", timeout=3600)
    secs = round(time.perf_counter() - t0, 1)
    if p.returncode != 0:
        return None, f"eval_blind.py exited {p.returncode}: {(p.stderr or p.stdout)[-400:]}"
    return json.loads((EVAL / "current.json").read_text(encoding="utf-8")), f"{secs} s"


def run_suite(path: str) -> dict:
    xml = EVAL / f".junit_{Path(path).stem}.xml"
    if not (BACKEND / path).exists():
        return {"status": "missing", "file": path}
    t0 = time.perf_counter()
    p = subprocess.run([str(PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", path, f"--junitxml={xml}"], cwd=BACKEND,
                       env=_env(), capture_output=True, text=True, encoding="utf-8", timeout=1800)
    out: dict = {"file": path, "seconds": round(time.perf_counter() - t0, 1)}
    if not xml.exists():
        return {**out, "status": "error", "detail": (p.stderr or p.stdout)[-300:]}
    root = ET.parse(xml).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    xml.unlink()
    n, f, e, s = (int(suite.get(k, 0)) for k in ("tests", "failures", "errors", "skipped"))
    return {**out, "status": "pass" if (f + e) == 0 and n > s else "fail", "tests": n, "passed": n - f - e - s, "failed": f + e, "skipped": s}


def recorded_run() -> dict:
    sys.path.insert(0, str(BACKEND))
    try:
        from app.llm.replay import run_info
        return run_info() or {"status": "none"}
    except Exception as e:                     # reported, never hidden
        return {"status": "error", "detail": f"{type(e).__name__}: {e}"}


def baseline_wins(cur: dict) -> list[str]:
    out = []
    lead = cur.get("B-LEAD", {})
    if lead and not lead.get("beats_quote_on_mae", True):
        out.append(f"A5: 'trust the quote' P50 MAE {lead.get('p50_mae_trust_the_quote')} is better than ours {lead.get('p50_mae_agent')}; "
                   "the agent falls back to the baseline and says so.")
    cov = lead.get("p10_p90_coverage")
    if isinstance(cov, (int, float)) and not 0.78 <= cov <= 0.86:
        out.append(f"A5: interval coverage {cov} is outside the 0.78-0.86 target.")
    ask = cur.get("B-ASK", {})
    if ask.get("false_refusal_rate", 0) > 0:
        out.append(f"Ask: false-refusal rate {ask['false_refusal_rate']} (answerable questions the LLM-off path still abstains on).")
    return out


def build(cur: dict | None, first: dict | None, blind_note: str, suites: dict, rec: dict) -> dict:
    rows = []
    for s, k, label, target, lower in HEADLINE:
        rows.append({"set": s, "metric": k, "label": label, "target": target, "lower_is_better": lower,
                     "first_run": (first or {}).get(s, {}).get(k), "now": (cur or {}).get(s, {}).get(k)})
    return {
        "status": "generated", "generated_on": date.today().isoformat(), "llm_mode": "off", "cost_per_run_usd": 0.0,
        "seals": (cur or first or {}).get("seals", {}), "blind_run": blind_note, "metrics": rows,
        "a5_method": (cur or {}).get("B-LEAD", {}).get("methods"),
        "a5_beats_quote": (cur or {}).get("B-LEAD", {}).get("beats_quote_on_mae"),
        "suites": suites, "recorded_run": rec, "baseline_still_wins": baseline_wins(cur or {}),
        "how_we_test": [
            "Sealed blind sets (B-LEVEL 20 bid packages, B-SUBM 20 submittals, B-LEAD time-ordered rows, B-ASK 40 questions "
            "with 10 injections) were generated once by a separate script and sealed with SHA-256 manifests before tuning.",
            "First-run scores were recorded before any agent change and are never overwritten; current scores are shown beside them.",
            "Every run here uses LLM_MODE=off: every number comes from rules and is checked against its source document.",
            "Corrupted-claims and compromised-model sets plant wrong citations and a hostile model; the guards must catch all of them.",
        ],
    }


def markdown(p: dict) -> str:
    L = ["# Proof report (E-05)", "", f"Generated {p['generated_on']} by `scripts/eval_all.py`. LLM_MODE=off, cost per run "
         f"USD {p['cost_per_run_usd']:.2f}. Blind run: {p['blind_run']}.", "",
         "Seals: " + ", ".join(f"{k} `{v}`" for k, v in p["seals"].items()), "",
         "## Sealed blind sets: first run vs now", "", "| Metric | Target | First run | Now |", "|---|---|---|---|"]
    for r in p["metrics"]:
        L.append(f"| {r['label']} | {r['target'] or '-'} | {r['first_run']} | {r['now']} |")
    L += ["", f"A5 method used: {p['a5_method']}; beats 'trust the quote' on P50 MAE: **{p['a5_beats_quote']}**.", "",
          "## Proof suites", "", "| Suite | Result | Passed / tests |", "|---|---|---|"]
    for key, (label, _) in SUITES.items():
        s = p["suites"].get(key, {})
        L.append(f"| {label} | {s.get('status')} | {s.get('passed', '-')} / {s.get('tests', '-')} |")
    rec = p["recorded_run"]
    L += ["", "## Recorded run (X-04)", "", "None recorded." if rec.get("status") == "none" else
          f"`{rec.get('replay_id')}`: {rec.get('calls')} recorded calls. {rec.get('note', '')}", "",
          "## Where the baseline still wins", ""]
    L += [f"- {w}" for w in p["baseline_still_wins"]] or ["- Nothing on the measured metrics."]
    L += ["", "## How we test", ""] + [f"- {h}" for h in p["how_we_test"]]
    return "\n".join(L) + "\n"


def main() -> int:
    skip_blind = "--skip-blind" in sys.argv
    if skip_blind and (EVAL / "current.json").exists():
        cur, note = json.loads((EVAL / "current.json").read_text(encoding="utf-8")), "not re-run (--skip-blind); last current.json"
    else:
        cur, note = run_blind()
    first = json.loads((EVAL / "first_run.json").read_text(encoding="utf-8")) if (EVAL / "first_run.json").exists() else None
    suites = {k: run_suite(path) for k, (_, path) in SUITES.items()}
    proof = build(cur, first, note, suites, recorded_run())
    (EVAL / "REPORT.md").write_text(markdown(proof), encoding="utf-8")
    PROOF.parent.mkdir(parents=True, exist_ok=True)
    PROOF.write_text(json.dumps(proof, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {EVAL / 'REPORT.md'} and {PROOF}")
    return 0 if cur is not None and all(s.get("status") == "pass" for s in suites.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
