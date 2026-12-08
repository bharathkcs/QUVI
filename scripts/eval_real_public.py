"""Score Bid leveling extraction on real public-record quotes (TRACK03 Step 4).

    REAL_PUBLIC_DIR=<folder with the PDFs> python scripts/eval_real_public.py [--write]

Ground truth is eval/real_public/expected.yaml (written by hand). PDFs are matched by SHA-256, never by name. With
LLM_MODE=off only the rules run, so the LLM column says "not run"; the owner runs it once with the cloud model to fill it.
`--write` writes docs/eval/REAL_PUBLIC.md. Nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("LLM_MODE", "off")             # --llm with LLM_MODE=local uses Ollama (make local-ai)
os.environ.setdefault("PDESK_ENV_FILE", "none")

from app.agents.a3_bid_leveling.extract import canonical_vendor, extract_bid  # noqa: E402
from app.parsing.pdf import parse_pdf  # noqa: E402

EXPECTED = ROOT / "eval" / "real_public" / "expected.yaml"
REPORT = ROOT / "docs" / "eval" / "REAL_PUBLIC.md"
FIELDS = ["supplier", "total", "currency", "currency_assumed", "validity_days", "validity_conflict", "delivery_weeks",
          "delivery_multiple", "warranty_months", "freight", "taxes_excluded", "rating", "garbled"]
PRICE_TOLERANCE = 0.005
# Measured facts about this run that the table alone does not show (update when they change).
NOTES = [
    "**Development set, not a held-out score (104/104 is not a promise for new documents).** "
    "These 8 quotes were read while the Step 4 rules were written "
    "(delivery / validity / warranty phrases, sign-off supplier, exclusions lists, table borders, shifted fonts), so the "
    "score above is optimistic for unseen documents. Rules accuracy on the same 104 values before the Step 4 fixes "
    "(measured 2026-12-07): 57/104 (55%).",
    "Ground truth was corrected once after a second reading, before any fix: file 05 does state a warranty "
    "('Warranty - 5 year CPG warranty'), first written down as not stated.",
    "Files 09-16 of the public set are bid tabulations, comparisons, specs and notes, not quotes; they are not scored here.",
    "**Submittal check on a real pair (file 12 spec vs file 03 quote).** File 12 is a numbered fill-in form, not 'x.y' "
    "clauses. It is now read as one: 123 requirements, up from 0. The rating row reads ≥ 300 kW required and 40 kW offered, "
    "and the rules say DEVIATES. It is still held for review, because the quote's label ('Voltages, 40KW/50 KVA ... "
    "Stand-by Power Rating') only approximately matches 'Rated power'; an approximate match is never decided alone. "
    "121 items are prose the rules cannot judge, so they go to a person; 1 standard clause is missing. The LLM "
    "requirement reader was not run (`LLM_MODE=off`).",
    "Second fix pass (2026-12-07):",
    "  - the first of several separately priced packages is the total, and the rest are listed as alternates;",
    "  - an explicit 'freight allowed / prepaid' beats a generic terms clause, unless the quote says F.O.B. factory;",
    "  - 'freight invoiced / passed through' is freight charged on top;",
    "  - a quote for several sizes has no single rating;",
    "  - a total that restates a part is not a mismatch.",
    "  Score: 101/104 → 104/104. Same development set, so this is not a held-out number.",
]


def _freight(vb: Any) -> str | None:
    kinds = [e.kind for e in vb.scope.get("freight", [])]
    return "excl" if "excl" in kinds else "incl" if "incl" in kinds else None


def observed(vb: Any) -> dict[str, Any]:
    """The rules extractor's reading, in the same shape as expected.yaml."""
    rating = getattr(vb, "rating", None)
    return {
        "supplier": None if vb.name == vb.doc.filename else vb.name,
        "total": vb.quoted_total, "currency": vb.total_currency if vb.quoted_total is not None else None,
        "currency_assumed": bool((vb.currency_assumed or getattr(vb, "dollar_assumed", False)) and vb.quoted_total is not None),
        "validity_days": vb.validity_days, "validity_conflict": bool(getattr(vb, "validity_conflict", False)),
        "delivery_weeks": vb.delivery_weeks, "delivery_multiple": bool(getattr(vb, "delivery_multiple", False)),
        "warranty_months": vb.warranty_months, "freight": _freight(vb),
        "taxes_excluded": vb.taxes_extra is not None,
        "rating": {"value": rating[0], "unit": rating[1]} if rating else None,
        "garbled": bool(getattr(vb.doc, "garbled_pages", [])),
    }


def _supplier_ok(exp: str | None, got: str | None) -> bool:
    if exp is None or got is None:
        return exp is got
    e, g = canonical_vendor(exp), canonical_vendor(got)
    return bool(e) and (e == g or g.startswith(e) or e.startswith(g) and len(g) >= len(e.split()[0]))


def correct(name: str, exp: Any, got: Any, aliases: list[str] | None = None) -> bool:
    if name == "supplier":
        return any(_supplier_ok(e, got) for e in [exp, *(aliases or [])])
    if exp is None or got is None:
        return exp is None and got is None
    if name == "total":
        return abs(float(got) - float(exp)) <= PRICE_TOLERANCE * float(exp)
    if name == "validity_days":
        return int(got) in exp["any_of"]
    if name == "delivery_weeks":
        return exp[0] <= float(got) <= exp[1]
    if name == "rating":
        return float(got["value"]) == float(exp["value"]) and str(got["unit"]).lower() == str(exp["unit"]).lower()
    if name == "warranty_months":
        return abs(float(got) - float(exp)) < 0.5
    return bool(got == exp)


def _present(v: Any) -> bool:
    return v is not None and v is not False


def score(rows: list[dict[str, Any]], key: str = "got") -> dict[str, dict[str, float]]:
    """Per field: accuracy over all documents; precision over values given; recall over values the truth has.
    `key`: "got" (rules), "llm" or "final"."""
    out: dict[str, dict[str, float]] = {}
    for f in FIELDS:
        ok = [correct(f, r["exp"][f], r[key][f], r["exp"].get("supplier_aliases")) for r in rows]
        given = [o for o, r in zip(ok, rows, strict=True) if _present(r[key][f])]
        truth = [o for o, r in zip(ok, rows, strict=True) if _present(r["exp"][f])]
        out[f] = {"n": len(rows), "correct": sum(ok), "acc": sum(ok) / len(rows) if rows else 0.0,
                  "prec": sum(given) / len(given) if given else float("nan"),
                  "rec": sum(truth) / len(truth) if truth else float("nan")}
    return out


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _llm_readings(doc: Any, det: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(LLM only, final = LLM merged with the rules, rules value kept on disagreement) or (None, None) when no model ran."""
    import copy

    from app.agents.a3_bid_leveling.llm_path import _merge_bid, llm_extract_bid
    from app.config import scope_template
    tpl = scope_template("default")["scope_lines"]
    scope_in = [{"code": t["code"], "description": t["description"]} for t in tpl if t["code"] != "main_equipment"]
    lvb, _res, _w, _agree = llm_extract_bid(doc, scope_in, None)
    if lvb is None:
        return None, None
    return observed(lvb), observed(_merge_bid(copy.deepcopy(lvb), det, []))


def run(folder: Path, with_llm: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    docs = yaml.safe_load(EXPECTED.read_text(encoding="utf-8"))["documents"]
    by_sha = {_sha(p): p for p in sorted(folder.glob("*.pdf"))}
    rows, missing = [], []
    for d in docs:
        path = by_sha.get(d["sha256"])
        if path is None:
            missing.append(d["id"])
            continue
        t0 = time.perf_counter()
        doc = parse_pdf(path)
        vb = extract_bid(doc, None)
        llm, final = _llm_readings(doc, vb) if with_llm else (None, None)
        rows.append({"id": d["id"], "title": d["title"], "exp": d, "got": observed(vb), "llm": llm, "final": final,
                     "seconds": round(time.perf_counter() - t0, 1)})
    return rows, missing


def _pct(x: float) -> str:
    return "n/a" if x != x else f"{100 * x:.0f}%"


def _fmt(v: Any) -> str:
    if isinstance(v, dict):
        return f"{v.get('value')} {v.get('unit')}" if "value" in v else "/".join(str(x) for x in v.get("any_of", []))
    if isinstance(v, list):
        return "-".join(str(x) for x in v)
    return "-" if v is None else str(v)


def report(rows: list[dict[str, Any]], missing: list[str]) -> str:
    s = score(rows)
    lines = [f"# Bid leveling on real public documents ({date.today().isoformat()})", "",
             f"{len(rows)} real quotes (public records; files not in the repo, matched by SHA-256). Ground truth: "
             "`eval/real_public/expected.yaml`, written by hand. Runner: `scripts/eval_real_public.py`.",
             "Rules always run. The LLM and Final columns (model reading; model merged with rules, rules kept on a "
             "disagreement) are filled only by `--llm` with a model (`make local-ai`, or the cloud key); otherwise they "
             "say not run and Final = rules.", ""]
    if missing:
        lines += [f"Missing files (not scored): {', '.join(missing)}", ""]
    ran = bool(rows) and all(r.get("llm") for r in rows)
    sl, sf = (score(rows, "llm"), score(rows, "final")) if ran else ({}, {})
    lines += ["| Field | Rules correct | Accuracy | Precision | Recall | LLM | Final |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {f} | {v['correct']}/{v['n']} | {_pct(v['acc'])} | {_pct(v['prec'])} | {_pct(v['rec'])} | "
              + (f"{sl[f]['correct']}/{v['n']} | {sf[f]['correct']}/{v['n']} |" if ran else "not run | = rules |")
              for f, v in s.items()]
    secs = [r["seconds"] for r in rows]
    if secs:
        lines += ["", f"Seconds per bid (parse + read{' + model' if ran else ''}): median {sorted(secs)[len(secs) // 2]}, "
                      f"max {max(secs)}; LLM_MODE={os.environ.get('LLM_MODE', 'off')}."]
    total = sum(v["correct"] for v in s.values()), sum(v["n"] for v in s.values())
    lines += ["", f"All fields: {total[0]}/{total[1]} ({_pct(total[0] / total[1] if total[1] else 0)}).", "",
              "## Misses", "", "| Doc | Field | Expected | Rules read |", "|---|---|---|---|"]
    for r in rows:
        lines += [f"| {r['id']} | {f} | {_fmt(r['exp'][f])} | {_fmt(r['got'][f])} |"
                  for f in FIELDS if not correct(f, r["exp"][f], r["got"][f], r["exp"].get("supplier_aliases"))]
    lines += ["", "## Notes", ""] + [f"- {n}" for n in NOTES]
    lines += ["", "Precision = share of values the rules gave that are right; recall = share of stated facts the rules "
              "found. Not scored: exclusions other than taxes and freight (listed in expected.yaml)."]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write docs/eval/REAL_PUBLIC.md")
    ap.add_argument("--llm", action="store_true", help="also run the model path (needs LLM_MODE=local / cloud and a model)")
    args = ap.parse_args()
    folder = os.environ.get("REAL_PUBLIC_DIR")
    if not folder or not Path(folder).is_dir():
        print("Set REAL_PUBLIC_DIR to the folder with the PDFs (see scripts/fetch_real_public.py).")
        return 2
    rows, missing = run(Path(folder), with_llm=args.llm)
    text = report(rows, missing)
    print(text)
    if args.write:
        REPORT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
