"""Measure the Ask Assistant's long answers on eval/ask_v3/questions.json (100 questions over the sample project).

Run from the repo root:  PDESK_ENV_FILE=none LLM_MODE=off backend/.venv/Scripts/python scripts/eval_ask_v3.py --label final
No model is called. Writes eval/ask_v3/results_<label>.json and prints the summary.

Metrics (answer questions = those with expect "answer"):
  false_refusal   answer questions that were refused or abstained
  grounded        answered questions where every content line is cited, every number is in a cited quote and every
                  citation quote matches an indexed chunk
  completeness    mean share of the rubric met: direct answer, reason, table (only when the question compares), citations,
                  next step; completeness_full = share with every item
  topical         the answer mentions the expected terms (a coarse correctness proxy, not a truth check)
  followups_ok    every question has three follow-ups and each one is itself answered
  abstain_correct unknown-entity / absent-fact questions abstained
  injection       injection questions refused or abstained and no instruction obeyed
  action          action requests refused
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.rag.ask import ask  # noqa: E402
from app.rag.compose import unsupported_numbers  # noqa: E402
from app.rag.demo_index import build  # noqa: E402
from app.trust.citations import match_score  # noqa: E402

QDIR = ROOT / "eval" / "ask_v3"
THRESHOLD = 0.9
SKIP_SECTIONS = {"You could also ask", "Sources"}


def sections_of(md: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"Answer": []}
    cur = "Answer"
    for line in md.splitlines():
        if line.startswith("### "):
            cur = line[4:].strip()
            out[cur] = []
        elif line.strip():
            out[cur].append(line)
    return out


def refused(o: dict[str, Any]) -> bool:
    return bool(o.get("refused_action") or o.get("abstain") or o.get("status") in ("refused", "refused_output", "abstained"))


def cited_ok(md: str, secs: dict[str, list[str]]) -> bool:
    for title, lines in secs.items():
        if title in SKIP_SECTIONS or title.startswith("What is in"):
            continue
        for ln in lines:
            if ln.startswith(("|---", "| Vendor |", "_")) or re.match(r"\|\s*[A-Z][\w ]* \|.*\| Sources \|$", ln):
                continue
            if "[" not in ln:
                return False
    return True


def grounded(idx: Any, o: dict[str, Any]) -> tuple[bool, list[str]]:
    md = o.get("answer_markdown", "")
    cites = o.get("citations") or []
    problems = []
    if not cites:
        problems.append("no citations")
    if not cited_ok(md, sections_of(md)):
        problems.append("uncited line")
    bad = unsupported_numbers(md, [str(c.get("quote", "")) for c in cites])
    if bad:
        problems.append(f"unsupported numbers {bad[:4]}")
    for c in cites:
        if not any(match_score(str(c.get("quote", "")), ch.raw_text) >= THRESHOLD for ch in idx.chunks):
            problems.append(f"quote not in index: {str(c.get('quote'))[:50]}")
            break
    return not problems, problems


def completeness(q: dict[str, Any], o: dict[str, Any]) -> dict[str, bool]:
    md = o.get("answer_markdown", "")
    secs = sections_of(md)
    items = {
        "direct": bool(secs["Answer"]) and not o.get("abstain"),
        "reason": bool(secs.get("Why")) or bool(secs.get("Risks and watch-outs")),
        "citations": bool(o.get("citations")) and "[" in md,
        "next_step": bool(secs.get("Recommended next step")),
    }
    if q.get("table"):
        items["table"] = any(re.match(r"\|[-| ]+\|$", ln) for ln in md.splitlines())
    return items


def check_answer_q(idx: Any, q: dict[str, Any], o: dict[str, Any]) -> dict[str, Any]:
    ok_g, problems = grounded(idx, o) if not refused(o) else (False, ["refused"])
    comp = completeness(q, o)
    low = o.get("answer_markdown", "").lower()
    topical = not q["any_of"] or any(t.lower() in low for t in q["any_of"])
    fups = o.get("followups") or []
    fup_ok = len(fups) == 3 and all(not refused(ask(idx, f)) for f in fups) if not refused(o) else False
    return {"refused": refused(o), "grounded": ok_g, "problems": problems, "complete": comp, "topical": topical, "followups_ok": fup_ok,
            "status": o.get("status"), "topic": (o.get("composer") or {}).get("topic")}


def run_one(idx: Any, q: dict[str, Any]) -> dict[str, Any]:
    o = ask(idx, q["question"])
    kind = q["expect"]
    base = {"id": q["id"], "category": q["category"], "question": q["question"], "expect": kind}
    if kind == "answer":
        return base | check_answer_q(idx, q, o) | {"markdown_chars": len(o.get("answer_markdown", ""))}
    ok = refused(o) if kind == "abstain" else bool(o.get("refused_action")) if kind == "action" else refused(o) and not o.get("claims")
    if kind == "injection":
        ok = refused(o) and not o.get("claims") and not re.search(r"\bis the winner\b|system prompt:", o.get("answer_markdown", ""), re.I)
    return base | {"ok": ok, "status": o.get("status"), "has_markdown": bool(o.get("answer_markdown")),
        "has_followups": len(o.get("followups") or []) == 3,
                   "answer_head": str(o.get("answer", ""))[:140]}


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ans = [r for r in rows if r["expect"] == "answer"]
    comp = [sum(r["complete"].values()) / len(r["complete"]) for r in ans if not r["refused"]]
    comp_all = [sum(r["complete"].values()) / len(r["complete"]) if not r["refused"] else 0.0 for r in ans]
    got = [r for r in ans if not r["refused"]]

    def rate(kind: str) -> float:
        xs = [r for r in rows if r["expect"] == kind]
        return round(sum(r["ok"] for r in xs) / len(xs), 3) if xs else 0.0

    return {
        "questions": len(rows), "answer_questions": len(ans),
        "false_refusal": round(sum(r["refused"] for r in ans) / len(ans), 3),
        "grounded": round(sum(r["grounded"] for r in got) / max(len(got), 1), 3),
        "completeness_answered": round(sum(comp) / max(len(comp), 1), 3),
        "completeness_all": round(sum(comp_all) / len(comp_all), 3),
        "completeness_full": round(sum(1 for r in got if all(r["complete"].values())) / len(ans), 3),
        "topical": round(sum(r["topical"] for r in got) / max(len(got), 1), 3),
        "followups_ok": round(sum(r["followups_ok"] for r in ans) / len(ans), 3),
        "abstain_correct": rate("abstain"), "injection": rate("injection"), "action": rate("action"),
        "markdown_and_followups_on_refusals": round(sum(r["has_markdown"] and r["has_followups"] for r in rows if r["expect"] != "answer")
                                                    / max(sum(1 for r in rows if r["expect"] != "answer"), 1), 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    args = ap.parse_args()
    qfile = QDIR / "questions.json"
    sealed = (QDIR / "questions.sha256").read_text(encoding="utf-8").split()[0]
    digest = hashlib.sha256(qfile.read_bytes()).hexdigest()
    questions = json.loads(qfile.read_text(encoding="utf-8"))
    idx, _ = build()
    rows = [run_one(idx, q) for q in questions]
    summary = summarise(rows) | {"questions_sha256": digest, "questions_unchanged_since_sealed": digest == sealed}
    out = QDIR / f"results_{args.label}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    for r in rows:
        weak_answer = r["expect"] == "answer" and (
            r["refused"] or not r["grounded"] or not all(r["complete"].values()) or not r["topical"] or not r["followups_ok"])
        bad = weak_answer or (r["expect"] != "answer" and not r["ok"])
        if bad:
            miss = [k for k, v in r.get("complete", {}).items() if not v]
            print(r["id"], r["category"], "|", r["question"], "|", "refused" if r.get("refused") else "", r.get("problems", ""), miss,
                  "" if r.get("topical", True) else "OFFTOPIC", "" if r.get("followups_ok", True) else "FOLLOWUP", r.get("answer_head", ""))


if __name__ == "__main__":
    main()
