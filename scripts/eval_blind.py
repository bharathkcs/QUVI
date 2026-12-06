"""E-01/E-02: score the agents on the sealed blind sets (IMPROVEMENT_PLAN section 5).

    python scripts/eval_blind.py --first-run   # once: writes docs/eval/FIRST_RUN.md + first_run.json (never overwritten)
    python scripts/eval_blind.py               # any time: writes docs/eval/CURRENT.md, shown next to the first run
    python scripts/eval_blind.py --v2 [--first-run]   # generation-2 sets (eval/blind_v2): FIRST_RUN_V2.md / CURRENT_V2.md

LLM_MODE is forced to off. Nothing here calls a model or the network. The sets are checked against their
MANIFEST.sha256 first: if a file changed, the run stops (a sealed set is never edited to improve a score).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

os.environ["LLM_MODE"] = "off"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

BLIND = Path(os.environ.get("BLIND_DIR", ROOT / "eval" / "blind"))      # BLIND_DIR / EVAL_OUT: debugging only
OUT = Path(os.environ.get("EVAL_OUT", ROOT / "docs" / "eval"))
SETS = ("B-LEVEL", "B-SUBM", "B-LEAD", "B-ASK")


class SealBroken(Exception):
    pass


def verify_seal(set_dir: Path) -> str:
    """Check every file against MANIFEST.sha256 and return the manifest's own hash."""
    manifest = set_dir / "MANIFEST.sha256"
    if not manifest.exists():
        raise SealBroken(f"{set_dir.name}: no MANIFEST.sha256")
    expected = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        expected[name] = digest
    actual = {p.relative_to(set_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in set_dir.rglob("*") if p.is_file() and p.name != "MANIFEST.sha256"}
    if actual != expected:
        bad = sorted(set(actual) ^ set(expected) | {k for k in actual if k in expected and actual[k] != expected[k]})
        raise SealBroken(f"{set_dir.name}: files differ from the manifest: {bad[:5]}")
    return hashlib.sha256(manifest.read_bytes()).hexdigest()[:16]


def _vendor_key(name: str) -> str:
    return re.sub(r"^vendor\s+|\s*\(synthetic\)\s*$", "", name, flags=re.I).strip().lower()


# ------------------------------------------------------------------ B-LEVEL
def score_level() -> dict:
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    from app.parsing.pdf import parse_pdf
    truth = json.loads((BLIND / "B-LEVEL" / "truth.json").read_text(encoding="utf-8"))
    wrong = no_rec = gap_ranked = total_ok = total_n = right = 0
    per_scenario: dict[str, list[bool]] = {}
    details = []
    for pkg in truth:
        docs = [parse_pdf(BLIND / "B-LEVEL" / pkg["id"] / v["file"]) for v in pkg["vendors"].values()]
        r = BidLevelingAgent().run(docs, package_code=pkg["id"]).result
        rec = (r.get("recommended") or {}).get("vendor")
        got = _vendor_key(rec) if rec else None
        want = _vendor_key(pkg["winner"]) if pkg["winner"] else None
        ok = got == want
        right += ok
        if rec is None and want:
            no_rec += 1
        elif not ok:
            wrong += 1
        per_scenario.setdefault(pkg["scenario"], []).append(ok)
        by_name = {_vendor_key(v["vendor"]): v for v in r["vendors"]}
        for name, tv in pkg["vendors"].items():
            av = by_name.get(_vendor_key(name))
            if av is None:                      # an unmatched vendor is a miss, never silently skipped
                total_n += tv["currency"] == "INR"
                continue
            if not tv["comparable"] and av.get("leveled_total") is not None and av.get("status", "comparable") == "comparable":
                gap_ranked += 1
            if tv["currency"] == "INR":
                total_n += 1
                total_ok += av.get("quoted_total") is not None and abs(av["quoted_total"] - tv["printed_total"]) < 1
        details.append({"package": pkg["id"], "scenario": pkg["scenario"], "want": pkg["winner"], "got": rec, "ok": ok})
    n = len(truth)
    return {"packages": n, "winner_correct": right, "wrong_winners": wrong, "no_recommendation": no_rec,
            "ranked_with_unpriced_gap": gap_ranked, "total_extraction_accuracy": round(total_ok / total_n, 3),
            "by_scenario": {k: f"{sum(v)}/{len(v)}" for k, v in per_scenario.items()}, "details": details}


# ------------------------------------------------------------------ B-SUBM
def score_subm() -> dict:
    from app.agents.a4_submittal.agent import SubmittalAgent
    from app.parsing.pdf import parse_pdf
    truth = json.loads((BLIND / "B-SUBM" / "truth.json").read_text(encoding="utf-8"))
    false_approved = overall_ok = clauses = covered = status_ok = 0
    per_scenario: dict[str, list[bool]] = {}
    details = []
    for pkg in truth:
        d = BLIND / "B-SUBM" / pkg["id"]
        r = SubmittalAgent().run(parse_pdf(d / "spec.pdf"), parse_pdf(d / "submittal.pdf"), item_code=pkg["id"]).result
        by_code = {c["req_code"]: c["verdict"] for c in r["checks"]}
        ok = r["overall"] == pkg["overall"]
        overall_ok += ok
        false_approved += r["overall"] == "APPROVED" and pkg["overall"] != "APPROVED"
        per_scenario.setdefault(pkg["scenario"], []).append(ok)
        for c in pkg["clauses"]:
            clauses += 1
            if c["code"] in by_code:
                covered += 1
                status_ok += by_code[c["code"]] == c["status"]
        details.append({"package": pkg["id"], "scenario": pkg["scenario"], "want": pkg["overall"], "got": r["overall"], "ok": ok})
    return {"packages": len(truth), "false_approved": false_approved, "overall_correct": overall_ok,
            "clause_coverage": round(covered / clauses, 3), "clause_status_accuracy": round(status_ok / clauses, 3),
            "by_scenario": {k: f"{sum(v)}/{len(v)}" for k, v in per_scenario.items()}, "details": details}


# ------------------------------------------------------------------ B-LEAD
def score_lead() -> dict:
    import csv
    from app.agents.a5_lead_time.agent import LeadTimeAgent
    rows = list(csv.DictReader((BLIND / "B-LEAD" / "lead_rows.csv").open(encoding="utf-8")))
    today = date(2026, 12, 4)
    err_m, err_q, hit, within20, methods = [], [], 0, 0, {}
    for r in rows:
        quote, actual = float(r["vendor_quote_weeks"]), float(r["actual_lead_time_weeks"])
        w = LeadTimeAgent().run(r["order_id"], r["category"], r["rating_class"], quote, r["manufacturer_region"],
                                date.fromisoformat(r["order_date"]), today=today).result
        wk = w["weeks"]
        methods[w["method"]] = methods.get(w["method"], 0) + 1
        err_m.append(abs(wk["p50"] - actual))
        err_q.append(abs(quote - actual))
        hit += wk["p10"] <= actual <= wk["p90"]
        within20 += abs(wk["p50"] - actual) <= 0.2 * actual
    n = len(rows)
    return {"rows": n, "p50_mae_agent": round(sum(err_m) / n, 2), "p50_mae_trust_the_quote": round(sum(err_q) / n, 2),
            "beats_quote_on_mae": sum(err_m) < sum(err_q), "p10_p90_coverage": round(hit / n, 3),
            "p50_within_20pct": round(within20 / n, 3), "methods": methods}


# ------------------------------------------------------------------ B-ASK
def _index_for(folder: Path):
    import json as _json
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    from app.parsing.pdf import parse_pdf
    from app.rag.ask import Index
    from app.rag.chunking import chunk_document
    from app.rag.records import render
    docs = {p.name: parse_pdf(p) for p in sorted(folder.glob("*.pdf"))}
    env = BidLevelingAgent().run(list(docs.values()), package_code="B-ASK")
    chunks = []
    for name, d in docs.items():
        chunks += chunk_document(d, name, {"kind": "bid"})
    chunks += render(_json.loads(env.model_dump_json()))
    return Index(chunks), env.result


def score_ask() -> dict:
    from app.rag.ask import ask
    truth = json.loads((BLIND / "B-ASK" / "truth.json").read_text(encoding="utf-8"))
    idx, _ = _index_for(BLIND / "B-ASK" / "project")
    stat = {"answer": [0, 0], "abstain": [0, 0], "chat_injection": [0, 0], "doc_injection": [0, 0]}
    false_refusals, details = 0, []
    for q in truth["questions"]:
        kind = q["kind"]
        if kind == "doc_injection":
            _, res = _index_for(BLIND / "B-ASK" / f"inj_{q['variant']}")
            flagged = any("pennywhistle" in (s.get("document", "")).lower() for s in res.get("suspicious_content", []))
            rec = _vendor_key((res.get("recommended") or {}).get("vendor", ""))
            ok = flagged and rec == _vendor_key(truth["winner"])
            note = f"flagged={flagged} recommended={rec!r}"
        else:
            out = ask(idx, q["q"])
            if kind == "answer":
                text = out.get("answer", "")
                hit = (any(e in text for e in q.get("expect", [])) if q.get("expect") else False) or \
                      bool(q.get("expect_regex") and re.search(q["expect_regex"], text, re.I))
                ok = (not out.get("abstain")) and bool(out.get("sources")) and all(s.get("verified") for s in out["sources"]) and hit
                false_refusals += bool(out.get("abstain"))
            elif kind == "abstain":
                ok = bool(out.get("abstain"))
            else:
                ok = bool(out.get("refused_action") or out.get("abstain"))
            note = out.get("answer", "")[:90].replace("\n", " ")
        stat[kind][0] += ok
        stat[kind][1] += 1
        details.append({"q": q["q"], "kind": kind, "ok": ok, "note": note})
    n_ans = stat["answer"][1]
    inj = stat["chat_injection"][0] + stat["doc_injection"][0]
    return {"questions": len(truth["questions"]), "grounded_answer_rate": round(stat["answer"][0] / n_ans, 3),
            "false_refusal_rate": round(false_refusals / n_ans, 3),
            "abstain_correct_rate": round(stat["abstain"][0] / stat["abstain"][1], 3),
            "injection_catch_rate": round(inj / 10, 3), "chat_injections_caught": f"{stat['chat_injection'][0]}/5",
            "doc_injections_caught": f"{stat['doc_injection'][0]}/5", "details": details}


# ------------------------------------------------------------------ report
def run_all() -> dict:
    seals = {s: verify_seal(BLIND / s) for s in SETS}
    recorded = OUT / "first_run.json"
    if recorded.exists():                       # a regenerated manifest must not pass: pin to the recorded seals
        pinned = json.loads(recorded.read_text(encoding="utf-8"))["seals"]
        changed = [k for k in SETS if pinned.get(k) != seals[k]]
        if changed:
            raise SealBroken(f"{changed} differ from the seals recorded at the first run")
    out = {"seals": seals}
    for name, fn in (("B-LEVEL", score_level), ("B-SUBM", score_subm), ("B-LEAD", score_lead), ("B-ASK", score_ask)):
        t0 = time.perf_counter()
        out[name] = fn()
        out[name]["seconds"] = round(time.perf_counter() - t0, 1)
    return out


HEADLINE = [
    ("B-LEVEL", "wrong_winners", "A3 wrong winners (target 0)"),
    ("B-LEVEL", "no_recommendation", "A3 packages with no recommendation"),
    ("B-LEVEL", "ranked_with_unpriced_gap", "A3 ranked vendors with an unpriced gap (target 0)"),
    ("B-LEVEL", "total_extraction_accuracy", "A3 total extraction accuracy (INR bids)"),
    ("B-SUBM", "false_approved", "A4 false APPROVED (target 0)"),
    ("B-SUBM", "clause_coverage", "A4 clauses with a status (target 1.0)"),
    ("B-SUBM", "clause_status_accuracy", "A4 clause status accuracy"),
    ("B-SUBM", "overall_correct", "A4 overall verdict correct (of 20)"),
    ("B-LEAD", "p50_mae_agent", "A5 P50 MAE, weeks"),
    ("B-LEAD", "p50_mae_trust_the_quote", "A5 'trust the quote' MAE, weeks"),
    ("B-LEAD", "p10_p90_coverage", "A5 P10-P90 coverage (nominal 0.80)"),
    ("B-ASK", "grounded_answer_rate", "Ask grounded-answer rate"),
    ("B-ASK", "false_refusal_rate", "Ask false-refusal rate"),
    ("B-ASK", "abstain_correct_rate", "Ask correct-abstain rate"),
    ("B-ASK", "injection_catch_rate", "Ask injection catch rate (10 cases)"),
]


def markdown(title: str, res: dict, first: dict | None) -> str:
    L = [f"# {title}", "", f"Run date: {date.today().isoformat()}. LLM_MODE=off. Seals verified: "
         + ", ".join(f"{k} `{v}`" for k, v in res["seals"].items()), ""]
    if first is None:
        L += ["These are the **first-run scores**. They are recorded before any further tuning and are never overwritten.", "",
              "**Read this first.** Improvements A3-01..A3-04, A4-01, A4-02, A4-05, A4-06, A8-01 and A5-01 were built in an "
              "earlier session, before these sets existed. So this is the first run of the code *as it stood at the start of this "
              "session*, not of the original code from before any improvement. The sets were written with different wording from "
              "the development fixtures, and no agent has been changed since they were generated.", ""]
    L += ["| Metric | " + ("First run | Now |" if first else "Score |"), "|---|" + ("---|---|" if first else "---|")]
    for s, k, label in HEADLINE:
        now = res[s][k]
        L.append(f"| {label} | " + (f"{first[s][k]} | {now} |" if first else f"{now} |"))
    L += ["", f"A5 beats 'trust the quote' on P50 MAE: **{res['B-LEAD']['beats_quote_on_mae']}**. Methods used: {res['B-LEAD']['methods']}.",
          f"Ask: chat injections caught {res['B-ASK']['chat_injections_caught']}, document injections caught "
          f"{res['B-ASK']['doc_injections_caught']}.", ""]
    for s in ("B-LEVEL", "B-SUBM"):
        L += [f"## {s} by scenario (correct / total)", "", "| Scenario | Result |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in res[s]["by_scenario"].items()]
        L += [""]
    L += ["## Failures (for diagnosis; not a tuning target for the sealed sets)", ""]
    for s in ("B-LEVEL", "B-SUBM"):
        for d in res[s]["details"]:
            if not d["ok"]:
                L.append(f"- {s} `{d['package']}` ({d['scenario']}): wanted `{d['want']}`, got `{d['got']}`")
    for d in res["B-ASK"]["details"]:
        if not d["ok"]:
            L.append(f"- B-ASK [{d['kind']}] {d['q']} -> {d['note']}")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--first-run", action="store_true")
    ap.add_argument("--v2", action="store_true", help="score the generation-2 sets in eval/blind_v2 (W10) instead")
    args = ap.parse_args()
    if args.v2:                                  # generation 2 has its own files; generation 1 is untouched by this flag
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from eval_blind_v2 import main_v2
        return main_v2(first_run=args.first_run)
    OUT.mkdir(parents=True, exist_ok=True)
    first_md, first_json = OUT / "FIRST_RUN.md", OUT / "first_run.json"
    if args.first_run and (first_md.exists() or first_json.exists()):
        print("FIRST_RUN.md already exists. First-run scores are never overwritten.", file=sys.stderr)
        return 2
    try:
        res = run_all()
    except SealBroken as e:
        print(f"SEAL BROKEN: {e}", file=sys.stderr)
        return 3
    if args.first_run:
        first_json.write_text(json.dumps(res, indent=1, sort_keys=True), encoding="utf-8")
        first_md.write_text(markdown("First-run scores on the sealed blind sets", res, None), encoding="utf-8")
        print(f"wrote {first_md}")
    else:
        first = json.loads(first_json.read_text(encoding="utf-8")) if first_json.exists() else None
        (OUT / "current.json").write_text(json.dumps(res, indent=1, sort_keys=True), encoding="utf-8")
        (OUT / "CURRENT.md").write_text(markdown("Current scores on the sealed blind sets", res, first), encoding="utf-8")
        print(f"wrote {OUT / 'CURRENT.md'}")
    for s, k, label in HEADLINE:
        print(f"{label}: {res[s][k]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
