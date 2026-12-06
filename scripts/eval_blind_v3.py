"""W3: score the agents on the generation-3 sealed sets (eval/blind_v3, eval/holdout_v3).

    python scripts/eval_blind_v3.py --first-run                 # once: docs/eval/FIRST_RUN_V3.md + first_run_v3.json (never overwritten)
    python scripts/eval_blind_v3.py                             # any time: docs/eval/CURRENT_V3.md + current_v3.json
    python scripts/eval_blind_v3.py --dir eval/holdout_v3 --name HOLDOUT_V3 [--once]   # a fresh hold-out, scored once

Reuses the scoring functions of eval_blind_v2 (same metrics) on B-LEVEL, B-SUBM and B-LEAD. Reports carry aggregate numbers and
per-scenario counts only: no per-case expected values are printed, so the failures can guide general fixes without
exposing the truth. OCR cases are scored when an OCR engine (Tesseract or the bundled RapidOCR path) is available.
LLM_MODE is forced off; nothing calls a model or the network. Seals are verified before anything runs.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

os.environ["LLM_MODE"] = "off"
os.environ.setdefault("PDESK_ENV_FILE", "none")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import eval_blind_v2 as E  # noqa: E402
from eval_blind import SealBroken, verify_seal  # noqa: E402

SETS = ("B-LEVEL", "B-SUBM", "B-LEAD")
HEADLINE = [
    ("B-LEVEL", "wrong_winners", "Bid leveling wrong winners (target 0)"),
    ("B-LEVEL", "no_recommendation", "Bid leveling packages with no recommendation"),
    ("B-LEVEL", "ranked_with_unpriced_gap", "Bid leveling ranked vendors with an unpriced gap / no FX rate (target 0)"),
    ("B-LEVEL", "total_extraction_accuracy", "Bid leveling total extraction accuracy (INR bids)"),
    ("B-LEVEL", "winner_correct", "Bid leveling winner correct (of scored packages)"),
    ("B-LEVEL", "tie_marked_ready_with_conditions", "Bid leveling tie-band packages READY_WITH_CONDITIONS"),
    ("B-LEVEL", "collusion_pairs_flagged", "Bid leveling collusion pairs flagged"),
    ("B-SUBM", "false_approved", "Submittal check false APPROVED (target 0)"),
    ("B-SUBM", "clause_coverage", "Submittal check clauses with a status (target 1.0)"),
    ("B-SUBM", "clause_status_accuracy", "Submittal check clause status accuracy"),
    ("B-SUBM", "overall_correct", "Submittal check overall verdict correct (of scored)"),
    ("B-SUBM", "unread_pages_flagged", "Submittal check scanned submittals with a typed 'could not read page' result"),
    ("B-LEAD", "p50_mae_agent", "Lead time P50 MAE, weeks"),
    ("B-LEAD", "p50_mae_trust_the_quote", "Lead time 'trust the quote' MAE, weeks"),
    ("B-LEAD", "p10_p90_coverage", "Lead time P10-P90 coverage (nominal 0.80)"),
]


def _scrub(res: dict) -> dict:
    for s in ("B-LEVEL", "B-SUBM"):
        res[s].pop("details", None)
        res[s].pop("skipped", None)
    return res


def unread_pages_check() -> str:
    """With every OCR engine off, each scanned submittal must come back with a typed 'could not read page N' result and never
    APPROVED. Returns 'flagged/scanned'."""
    from app.agents.a4_submittal.agent import SubmittalAgent
    from app.parsing.pdf import parse_pdf
    prev = os.environ.get("OCR_ENGINE")
    os.environ["OCR_ENGINE"] = "off"
    try:
        scanned = [i for i in E._truth("B-SUBM") if i["ocr_required"]]
        ok = 0
        for it in scanned:
            d = E.BLIND / "B-SUBM" / it["id"]
            r = SubmittalAgent().run(parse_pdf(d / "spec.pdf"), parse_pdf(d / "submittal.pdf"), item_code=it["item_code"]).result
            ok += bool(r.get("unreadable_pages")) and r["overall"] != "APPROVED"
    finally:
        if prev is None:
            os.environ.pop("OCR_ENGINE", None)
        else:
            os.environ["OCR_ENGINE"] = prev
    return f"{ok}/{len(scanned)}"


def run_all(directory: Path, out: Path, pinned: Path | None) -> dict:
    E.BLIND, E.OUT = directory, out
    seals = {s: verify_seal(directory / s) for s in SETS}
    if pinned and pinned.exists():
        was = json.loads(pinned.read_text(encoding="utf-8"))["seals"]
        changed = [k for k in SETS if was.get(k) != seals[k]]
        if changed:
            raise SealBroken(f"{changed} differ from the seals recorded at the first run")
    res: dict = {"seals": seals, "ocr_available": E.ocr_available()}
    for name, fn in (("B-LEVEL", E.score_level), ("B-SUBM", E.score_subm), ("B-LEAD", E.score_lead)):
        t0 = time.perf_counter()
        res[name] = fn()
        res[name]["seconds"] = round(time.perf_counter() - t0, 1)
    res["B-SUBM"]["unread_pages_flagged"] = unread_pages_check()
    return res


def markdown(title: str, res: dict, first: dict | None) -> str:
    lines = [f"# {title}", "", f"Run date: {date.today().isoformat()}. LLM_MODE=off. OCR engine available: {res['ocr_available']}. "
             "Seals verified: " + ", ".join(f"{k} `{v}`" for k, v in res["seals"].items()), "",
             f"Scored: B-LEVEL {res['B-LEVEL']['scored']} of {res['B-LEVEL']['packages']} packages, B-SUBM {res['B-SUBM']['scored']} "
             f"of {res['B-SUBM']['packages']} submittals (the rest are scanned image-only cases when no OCR engine is available).", "",
             "| Metric | " + ("First run | Now |" if first else "Score |"), "|---|" + ("---|---|" if first else "---|")]
    for s, k, label in HEADLINE:
        now = res[s].get(k, "n/a")
        lines.append(f"| {label} | " + (f"{first[s].get(k, 'n/a')} | {now} |" if first else f"{now} |"))
    lead_h = res["B-LEAD"]["with_time_ordered_vendor_history"]
    lines += ["", f"Lead time beats 'trust the quote' on P50 MAE: **{res['B-LEAD']['beats_quote_on_mae']}**. Methods: {res['B-LEAD']['methods']}.",
              f"Lead time with time-ordered vendor history: P50 MAE {lead_h['p50_mae_agent']}, coverage {lead_h['p10_p90_coverage']}, "
              f"beats quote {lead_h['beats_quote_on_mae']}.", ""]
    sp = res["B-LEVEL"].get("by_scope_template")
    if sp:
        lines += [f"Scope template: native {sp['native']['winner_correct']}/{sp['native']['packages']} correct, "
                  f"fallback {sp['fallback']['winner_correct']}/{sp['fallback']['packages']} correct.", ""]
    for s in ("B-LEVEL", "B-SUBM"):
        lines += [f"## {s} by scenario (correct / scored)", "", "| Scenario | Result |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in res[s]["by_scenario"].items()] + [""]
    lines += ["Per-case expected values are intentionally not printed (sealed set; failures guide general fixes only).", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "eval" / "blind_v3"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "eval"))
    ap.add_argument("--name", default="V3", help="suffix for the output files (V3, HOLDOUT_V3)")
    ap.add_argument("--first-run", action="store_true")
    args = ap.parse_args()
    out, tag = Path(args.out), args.name
    out.mkdir(parents=True, exist_ok=True)
    first_md, first_json = out / f"FIRST_RUN_{tag}.md", out / f"first_run_{tag.lower()}.json"
    if args.first_run and (first_md.exists() or first_json.exists()):
        print(f"{first_md.name} already exists. First-run scores are never overwritten.", file=sys.stderr)
        return 2
    try:
        res = _scrub(run_all(Path(args.dir), out, None if args.first_run else first_json))
    except SealBroken as e:
        print(f"SEAL BROKEN: {e}", file=sys.stderr)
        return 3
    if args.first_run:
        first_json.write_text(json.dumps(res, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        first_md.write_text(markdown(f"First-run scores on the generation-3 sealed sets ({tag})", res, None), encoding="utf-8")
        print(f"wrote {first_md}")
    else:
        first = json.loads(first_json.read_text(encoding="utf-8")) if first_json.exists() else None
        (out / f"current_{tag.lower()}.json").write_text(json.dumps(res, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        (out / f"CURRENT_{tag}.md").write_text(markdown(f"Current scores on the generation-3 sealed sets ({tag})", res, first), encoding="utf-8")
        print(f"wrote {out / f'CURRENT_{tag}.md'}")
    for s, k, label in HEADLINE:
        print(f"{label}: {res[s].get(k, 'n/a')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
