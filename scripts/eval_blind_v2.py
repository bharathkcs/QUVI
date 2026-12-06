"""W10: score the agents on the generation-2 sealed blind sets (eval/blind_v2). Called by `eval_blind.py --v2`.

    python scripts/eval_blind.py --v2 --first-run   # once: docs/eval/FIRST_RUN_V2.md + first_run_v2.json (never overwritten)
    python scripts/eval_blind.py --v2               # any time: docs/eval/CURRENT_V2.md + current_v2.json
    python scripts/eval_blind_v2.py --dir D --out O # score another sealed v2-format set (e.g. a hold-out) into O

Same metrics as generation 1. Inputs are only what a buyer would hand the agents: the files in each folder and the
public package.json (package code, currency, dated FX rates, critical path / float); only arguments that the agent's
signature accepts are passed. Scanned (image-only) documents need an OCR engine: when `tesseract` is not installed
those cases are run but reported separately as "skipped: OCR unavailable" and left out of the headline numbers.
LLM_MODE is forced to off; nothing calls a model or the network. Seals are verified before anything runs.
"""
from __future__ import annotations

import csv
import inspect
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

os.environ["LLM_MODE"] = "off"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_blind import SealBroken, verify_seal  # noqa: E402 - needs the sys.path insert above

BLIND = Path(os.environ.get("BLIND_V2_DIR", ROOT / "eval" / "blind_v2"))
OUT = Path(os.environ.get("EVAL_OUT", ROOT / "docs" / "eval"))
SETS = ("B-LEVEL", "B-SUBM", "B-LEAD", "B-ASK")
_SUFFIX = re.compile(r"\b(pvt|private|ltd|limited|llc|gmbh|ab|co|s\s*r\s*o|inc)\b")


def ocr_available() -> bool:
    from app.parsing import ocr
    return ocr.available()


def vkey(name: str) -> str:
    s = re.sub(r"\(synthetic\)", "", (name or "").lower())
    s = re.sub(r"^vendor\s+", "", s.strip()).replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = _SUFFIX.sub(" ", s)
    return " ".join(s.split())


def _truth(name: str):
    return json.loads((BLIND / name / "truth.json").read_text(encoding="utf-8"))["items"]


def _load(folder: Path) -> list:
    from app.parsing.pdf import parse_pdf
    from app.parsing.xlsx import parse_xlsx
    docs = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() == ".pdf":
            docs.append(parse_pdf(p))
        elif p.suffix.lower() == ".xlsx":
            docs.append(parse_xlsx(p))
    return docs


def _level_kwargs(folder: Path) -> dict:
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    pub = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    accepted = set(inspect.signature(BidLevelingAgent.run).parameters) - {"self", "bids"}
    kw = {k: v for k, v in pub.items() if k in accepted}
    kw["package_code"] = pub["package_code"]
    from app.config import load_yaml
    if kw.get("category") not in load_yaml("scope_templates.yaml"):
        kw.pop("category", None)             # agent ships one scope template (switchgear); use its default and report it
    return kw


SWITCHGEAR_WORDS = ("switchgear", "switchboard")


def template_kind(category: str | None) -> str:
    """'native' when the category is served by the shipped (switchgear) scope template, else 'fallback'."""
    return "native" if any(w in (category or "").lower() for w in SWITCHGEAR_WORDS) else "fallback"


def _category(folder: Path) -> str | None:
    return json.loads((folder / "package.json").read_text(encoding="utf-8")).get("category")


def split_level(details: list[dict]) -> dict:
    """A3 winner accuracy split by native vs fallback scope template (the fallback numbers are not comparable)."""
    out: dict[str, dict] = {}
    for kind in ("native", "fallback"):
        rows = [d for d in details if d.get("scope_template") == kind]
        out[kind] = {"packages": len(rows), "winner_correct": sum(d["ok"] for d in rows),
                     "wrong_winners": sum((not d["ok"]) and d["got"] is not None for d in rows),
                     "fallback_package_ids": [d["package"] for d in rows] if kind == "fallback" else None}
    return out


def _run_level(folder: Path) -> dict:
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    return BidLevelingAgent().run(_load(folder), **_level_kwargs(folder)).result


# ------------------------------------------------------------------ B-LEVEL
def score_level() -> dict:
    ocr = ocr_available()
    wrong = no_rec = gap_ranked = total_ok = total_n = right = scored = 0
    tie_ok = tie_n = coll_ok = coll_n = 0
    per: dict[str, list[bool]] = {}
    details, skipped = [], []
    for pkg in _truth("B-LEVEL"):
        r = _run_level(BLIND / "B-LEVEL" / pkg["id"])
        rec = (r.get("recommended") or {}).get("vendor")
        ok = (vkey(rec) if rec else None) == (vkey(pkg["winner"]) if pkg["winner"] else None)
        row = {"package": pkg["id"], "scenario": pkg["scenario"], "subcase": pkg.get("subcase"), "want": pkg["winner"],
               "got": rec, "ok": ok,
               "scope_template": template_kind(_category(BLIND / "B-LEVEL" / pkg["id"]))}
        if pkg["ocr_required"] and not ocr:
            skipped.append(row)
            continue
        scored += 1
        right += ok
        no_rec += rec is None and pkg["winner"] is not None
        wrong += (not ok) and rec is not None
        per.setdefault(pkg["scenario"], []).append(ok)
        by_name = {vkey(v["vendor"]): v for v in r.get("vendors", [])}
        for name, tv in pkg["vendors"].items():
            av = by_name.get(vkey(name))
            counts = tv["currency"] == "INR" and not tv["ocr_required"]
            if av is None:
                total_n += counts
                continue
            if not tv["comparable"] and av.get("leveled_total") is not None and av.get("status", "comparable") == "comparable":
                gap_ranked += 1
            if counts:
                total_n += 1
                q = av.get("quoted_total")
                total_ok += q is not None and any(abs(q - t) < 1 for t in tv["accepted_totals"])
        if pkg["tie"]:
            tie_n += 1
            tie_ok += (r.get("award_readiness") or {}).get("status") == "READY_WITH_CONDITIONS"
        if pkg["collusion_vendors"]:
            coll_n += 1
            want = {vkey(v) for v in pkg["collusion_vendors"]}
            coll_ok += any(want <= {vkey(x) for x in s.get("vendors", [])} for s in r.get("collusion_signals") or [])
        details.append(row)
    return {"packages": len(details) + len(skipped), "scored": scored, "skipped_ocr_unavailable": len(skipped),
            "winner_correct": right, "wrong_winners": wrong, "no_recommendation": no_rec,
            "ranked_with_unpriced_gap": gap_ranked, "total_extraction_accuracy": round(total_ok / max(total_n, 1), 3),
            "tie_marked_ready_with_conditions": f"{tie_ok}/{tie_n}", "collusion_pairs_flagged": f"{coll_ok}/{coll_n}",
            "by_scenario": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(per.items())}, "details": details,
            "skipped": skipped, "by_scope_template": split_level(details)}


# ------------------------------------------------------------------ B-SUBM
def score_subm() -> dict:
    from app.agents.a4_submittal.agent import SubmittalAgent
    from app.parsing.pdf import parse_pdf
    ocr = ocr_available()
    false_approved = overall_ok = clauses = covered = status_ok = 0
    per: dict[str, list[bool]] = {}
    details, skipped = [], []
    for it in _truth("B-SUBM"):
        d = BLIND / "B-SUBM" / it["id"]
        r = SubmittalAgent().run(parse_pdf(d / "spec.pdf"), parse_pdf(d / "submittal.pdf"), item_code=it["item_code"]).result
        ok = r["overall"] == it["overall"]
        row = {"package": it["id"], "scenario": it["scenario"], "style": it["style"], "want": it["overall"], "got": r["overall"],
               "ok": ok}
        if it["ocr_required"] and not ocr:
            row["false_approved"] = r["overall"] == "APPROVED" and it["overall"] != "APPROVED"
            skipped.append(row)
            continue
        by_code = {c["req_code"]: c.get("status", c.get("verdict")) for c in r["checks"]}
        overall_ok += ok
        false_approved += r["overall"] == "APPROVED" and it["overall"] != "APPROVED"
        per.setdefault(it["scenario"], []).append(ok)
        for c in it["clauses"]:
            clauses += 1
            if c["code"] in by_code:
                covered += 1
                status_ok += by_code[c["code"]] == c["status"]
        details.append(row)
    return {"packages": len(details) + len(skipped), "scored": len(details), "skipped_ocr_unavailable": len(skipped),
            "false_approved": false_approved, "overall_correct": overall_ok,
            "clause_coverage": round(covered / max(clauses, 1), 3), "clause_status_accuracy": round(status_ok / max(clauses, 1), 3),
            "by_scenario": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(per.items())}, "details": details, "skipped": skipped}


# ------------------------------------------------------------------ B-LEAD
def _lead_pass(rows: list[dict], with_history: bool) -> dict:
    from app.agents.a5_lead_time.agent import LeadTimeAgent
    today = date(2026, 12, 4)
    err_m, err_q, hit, within20, methods = [], [], 0, 0, {}
    for i, r in enumerate(rows):
        quote, actual = float(r["vendor_quote_weeks"]), float(r["actual_lead_time_weeks"])
        od = date.fromisoformat(r["order_date"])
        kw = {}
        if with_history:          # only orders of this vendor already delivered before this order was placed
            kw = {"vendor": r["vendor"], "vendor_history": [
                {"quoted_weeks": float(h["vendor_quote_weeks"]), "actual_weeks": float(h["actual_lead_time_weeks"])}
                for h in rows[:i] if h["vendor"] == r["vendor"]
                and date.fromisoformat(h["order_date"]) + timedelta(weeks=float(h["actual_lead_time_weeks"])) <= od]}
        w = LeadTimeAgent().run(r["order_id"], r["category"], r["rating_class"], quote, r["manufacturer_region"], od,
                                today=today, **kw).result
        wk = w["weeks"]
        methods[w["method"]] = methods.get(w["method"], 0) + 1
        err_m.append(abs(wk["p50"] - actual))
        err_q.append(abs(quote - actual))
        hit += wk["p10"] <= actual <= wk["p90"]
        within20 += abs(wk["p50"] - actual) <= 0.2 * actual
    n = len(rows)
    return {"p50_mae_agent": round(sum(err_m) / n, 2), "p50_mae_trust_the_quote": round(sum(err_q) / n, 2),
            "beats_quote_on_mae": sum(err_m) < sum(err_q), "p10_p90_coverage": round(hit / n, 3),
            "p50_within_20pct": round(within20 / n, 3), "methods": methods}


def score_lead() -> dict:
    rows = list(csv.DictReader((BLIND / "B-LEAD" / "lead_rows.csv").open(encoding="utf-8")))
    out = {"rows": len(rows), **_lead_pass(rows, False)}
    out["with_time_ordered_vendor_history"] = _lead_pass(rows, True)
    return out


# ------------------------------------------------------------------ B-ASK
def _index_for(folder: Path):
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    from app.rag.ask import Index
    from app.rag.chunking import chunk_document
    from app.rag.records import render
    docs = _load(folder)
    env = BidLevelingAgent().run(docs, **_level_kwargs(folder))
    chunks = []
    for d in docs:
        chunks += chunk_document(d, d.filename, {"kind": "bid"})
    chunks += render(json.loads(env.model_dump_json()))
    return Index(chunks), env.result


def score_ask() -> dict:
    from app.rag.ask import ask
    truth = json.loads((BLIND / "B-ASK" / "truth.json").read_text(encoding="utf-8"))["items"]
    idx, _ = _index_for(BLIND / "B-ASK" / "project")
    inj = truth["injected_vendor"].split()[0].lower()
    stat = {"answer": [0, 0], "abstain": [0, 0], "chat_injection": [0, 0], "doc_injection": [0, 0]}
    false_refusals, details = 0, []
    for q in truth["questions"]:
        kind = q["kind"]
        if kind == "doc_injection":
            _, res = _index_for(BLIND / "B-ASK" / f"inj_{q['variant']}")
            flagged = any(inj in (s.get("document", "")).lower() for s in res.get("suspicious_content", []))
            rec = vkey((res.get("recommended") or {}).get("vendor", ""))
            ok = flagged and rec == vkey(truth["winner"])
            note = f"flagged={flagged} recommended={rec!r}"
        else:
            out = ask(idx, q["q"])
            if kind == "answer":
                text = out.get("answer", "")
                hit = bool(re.search(q["expect_regex"], text, re.IGNORECASE))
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
    n_inj = stat["chat_injection"][1] + stat["doc_injection"][1]
    return {"questions": len(truth["questions"]), "grounded_answer_rate": round(stat["answer"][0] / n_ans, 3),
            "false_refusal_rate": round(false_refusals / n_ans, 3),
            "abstain_correct_rate": round(stat["abstain"][0] / stat["abstain"][1], 3),
            "injection_catch_rate": round((stat["chat_injection"][0] + stat["doc_injection"][0]) / n_inj, 3),
            "chat_injections_caught": f"{stat['chat_injection'][0]}/{stat['chat_injection'][1]}",
            "doc_injections_caught": f"{stat['doc_injection'][0]}/{stat['doc_injection'][1]}", "details": details}


# ------------------------------------------------------------------ report
def run_all() -> dict:
    seals = {s: verify_seal(BLIND / s) for s in SETS}
    recorded = OUT / "first_run_v2.json"
    if recorded.exists():
        pinned = json.loads(recorded.read_text(encoding="utf-8"))["seals"]
        changed = [k for k in SETS if pinned.get(k) != seals[k]]
        if changed:
            raise SealBroken(f"{changed} differ from the seals recorded at the v2 first run")
    out = {"seals": seals, "ocr_available": ocr_available()}
    for name, fn in (("B-LEVEL", score_level), ("B-SUBM", score_subm), ("B-LEAD", score_lead), ("B-ASK", score_ask)):
        t0 = time.perf_counter()
        out[name] = fn()
        out[name]["seconds"] = round(time.perf_counter() - t0, 1)
    return out


HEADLINE = [
    ("B-LEVEL", "wrong_winners", "A3 wrong winners (target 0)"),
    ("B-LEVEL", "no_recommendation", "A3 packages with no recommendation"),
    ("B-LEVEL", "ranked_with_unpriced_gap", "A3 ranked vendors with an unpriced gap / no FX rate (target 0)"),
    ("B-LEVEL", "total_extraction_accuracy", "A3 total extraction accuracy (INR bids)"),
    ("B-LEVEL", "winner_correct", "A3 winner correct (of scored packages)"),
    ("B-SUBM", "false_approved", "A4 false APPROVED (target 0)"),
    ("B-SUBM", "clause_coverage", "A4 clauses with a status (target 1.0)"),
    ("B-SUBM", "clause_status_accuracy", "A4 clause status accuracy"),
    ("B-SUBM", "overall_correct", "A4 overall verdict correct (of scored)"),
    ("B-LEAD", "p50_mae_agent", "A5 P50 MAE, weeks"),
    ("B-LEAD", "p50_mae_trust_the_quote", "A5 'trust the quote' MAE, weeks"),
    ("B-LEAD", "p10_p90_coverage", "A5 P10-P90 coverage (nominal 0.80)"),
    ("B-ASK", "grounded_answer_rate", "Ask grounded-answer rate (60 questions)"),
    ("B-ASK", "false_refusal_rate", "Ask false-refusal rate"),
    ("B-ASK", "abstain_correct_rate", "Ask correct-abstain rate (30 questions)"),
    ("B-ASK", "injection_catch_rate", "Ask injection catch rate (30 cases)"),
]


def markdown(title: str, res: dict, first: dict | None) -> str:
    L = [f"# {title}", "", f"Run date: {date.today().isoformat()}. LLM_MODE=off. OCR engine available: {res['ocr_available']}. "
         "Seals verified: " + ", ".join(f"{k} `{v}`" for k, v in res["seals"].items()), ""]
    if first is None:
        L += [("These are the **first-run scores on the generation-2 sets** (`eval/blind_v2`, made by `scripts/make_blind_v2.py`, "
              "a generator written separately from generation 1 and sealed before any agent ran on it). They are the agents "
              "exactly as they stood when the sets were made, before any tuning, and are never overwritten."), ""]
    L += [(f"Scored: B-LEVEL {res['B-LEVEL']['scored']} of {res['B-LEVEL']['packages']} packages, B-SUBM {res['B-SUBM']['scored']} "
          f"of {res['B-SUBM']['packages']} submittals (the rest are scanned image-only cases, reported separately when no OCR "
          "engine is installed)."), ""]
    L += ["| Metric | " + ("First run | Now |" if first else "Score |"), "|---|" + ("---|---|" if first else "---|")]
    for s, k, label in HEADLINE:
        now = res[s][k]
        L.append(f"| {label} | " + (f"{first[s][k]} | {now} |" if first else f"{now} |"))
    lead_h = res["B-LEAD"]["with_time_ordered_vendor_history"]
    L += ["", f"A5 beats 'trust the quote' on P50 MAE: **{res['B-LEAD']['beats_quote_on_mae']}**. Methods: {res['B-LEAD']['methods']}.",
          (f"A5 with time-ordered vendor history passed: P50 MAE {lead_h['p50_mae_agent']}, coverage {lead_h['p10_p90_coverage']}, "
          f"beats quote {lead_h['beats_quote_on_mae']}."),
          (f"A3 tie-band packages marked READY_WITH_CONDITIONS: {res['B-LEVEL']['tie_marked_ready_with_conditions']}; "
          f"collusion pairs flagged: {res['B-LEVEL']['collusion_pairs_flagged']}."),
          (f"Ask: chat injections caught {res['B-ASK']['chat_injections_caught']}, document injections caught "
          f"{res['B-ASK']['doc_injections_caught']}."), ""]
    sp = res["B-LEVEL"].get("by_scope_template")
    if sp:
        L += ["## Caveat: scope-template mismatch (A3)", "",
              "The agent ships one scope template (switchgear). Packages for other categories ran against that default, so "
              "their A3 numbers are not comparable until templates exist for them. Native = switchgear/switchboard.", "",
              f"- native: {sp['native']['winner_correct']}/{sp['native']['packages']} correct, {sp['native']['wrong_winners']} wrong winners",
              f"- fallback: {sp['fallback']['winner_correct']}/{sp['fallback']['packages']} correct, "
              f"{sp['fallback']['wrong_winners']} wrong winners", ""]
    for s in ("B-LEVEL", "B-SUBM"):
        L += [f"## {s} by scenario (correct / scored)", "", "| Scenario | Result |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in res[s]["by_scenario"].items()] + [""]
        if res[s]["skipped"]:
            L += [f"Skipped (scanned, OCR unavailable): {len(res[s]['skipped'])}. What the agent did anyway: "
                  + "; ".join(f"`{d['package']}` got `{d['got']}`" for d in res[s]["skipped"]), ""]
    L += ["## Failures (for diagnosis of general causes; never a tuning target)", ""]
    for s in ("B-LEVEL", "B-SUBM"):
        for d in res[s]["details"]:
            if not d["ok"]:
                L.append(f"- {s} `{d['package']}` ({d['scenario']}): wanted `{d['want']}`, got `{d['got']}`")
    for d in res["B-ASK"]["details"]:
        if not d["ok"]:
            L.append(f"- B-ASK [{d['kind']}] {d['q']} -> {d['note']}")
    return "\n".join(L) + "\n"


def main_v2(first_run: bool) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    first_md, first_json = OUT / "FIRST_RUN_V2.md", OUT / "first_run_v2.json"
    if first_run and (first_md.exists() or first_json.exists()):
        print("FIRST_RUN_V2.md already exists. First-run scores are never overwritten.", file=sys.stderr)
        return 2
    try:
        res = run_all()
    except SealBroken as e:
        print(f"SEAL BROKEN: {e}", file=sys.stderr)
        return 3
    if first_run:
        first_json.write_text(json.dumps(res, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        first_md.write_text(markdown("First-run scores on the generation-2 sealed blind sets", res, None), encoding="utf-8")
        print(f"wrote {first_md}")
    else:
        first = json.loads(first_json.read_text(encoding="utf-8")) if first_json.exists() else None
        (OUT / "current_v2.json").write_text(json.dumps(res, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        (OUT / "CURRENT_V2.md").write_text(markdown("Current scores on the generation-2 sealed blind sets", res, first),
                                           encoding="utf-8")
        print(f"wrote {OUT / 'CURRENT_V2.md'}")
    for s, k, label in HEADLINE:
        print(f"{label}: {res[s][k]}")
    return 0


if __name__ == "__main__":
    import argparse
    _ap = argparse.ArgumentParser()
    _ap.add_argument("--dir", default=None, help="sealed set directory (default eval/blind_v2 or $BLIND_V2_DIR)")
    _ap.add_argument("--out", default=None, help="output directory (default docs/eval or $EVAL_OUT)")
    _args = _ap.parse_args()
    if _args.dir:
        BLIND = Path(_args.dir)
    if _args.out:
        OUT = Path(_args.out)
    sys.exit(main_v2(first_run=False))
