"""Lead time from real public quotes (TRACK03 Step 9).

datasets/lead_times_public.csv holds lead-time statements read from public bid documents (URL, page, line and the printed
words; see docs/DATASET_CARD.md). For an item's equipment family this module gives the P10 / P50 / P90 of the quoted
weeks (midpoint of each quoted range) with "based on N public quotes, dated ...". Below MIN_POINTS the range is shown
but marked not enough, and Lead time lowers its confidence instead of relying on it.
"""
from __future__ import annotations

import csv
from functools import lru_cache
from typing import Any

import numpy as np

from app.agents.base import Envelope, SourceBook, band
from app.config import REPO_ROOT

PATH = REPO_ROOT / "datasets" / "lead_times_public.csv"
MIN_POINTS = 8
SMALL_N_FACTOR = 0.85               # confidence multiplier when the public evidence for the family is thin
_FAMILIES = (("transfer switch", ("transfer switch", "ats")), ("transformer", ("transformer",)),
             ("generator", ("generator", "genset", "gen set")))


@lru_cache(maxsize=1)
def _cached() -> tuple[dict[str, str], ...]:
    if not PATH.exists():
        return ()
    with open(PATH, encoding="utf-8", newline="") as fh:
        return tuple(dict(r) for r in csv.DictReader(fh))


def load() -> list[dict[str, str]]:
    return list(_cached())


def family(category: str) -> str | None:
    low = f" {category.lower()} "
    return next((f for f, words in _FAMILIES if any(f" {w}" in low for w in words)), None)


def public_range(category: str) -> dict[str, Any] | None:
    fam = family(category)
    rows = [r for r in load() if fam and r["family"] == fam]
    if not rows:
        return None
    mids = np.array([(float(r["low_weeks"]) + float(r["high_weeks"])) / 2 for r in rows])
    p10, p50, p90 = (round(float(np.percentile(mids, q)), 1) for q in (10, 50, 90))
    dates = sorted(r["quote_date"] for r in rows)
    n, enough = len(rows), len(rows) >= MIN_POINTS
    text = (f"Public quotes for {fam}s: P10-P90 {p10:g}-{p90:g} weeks (median {p50:g}), based on {n} public quotes dated "
            f"{dates[0]} to {dates[-1]}" + ("." if enough else f"; fewer than {MIN_POINTS}, so shown for reference only."))
    return {"family": fam, "n": n, "enough": enough, "p10": p10, "p50": p50, "p90": p90, "dated_from": dates[0],
            "dated_to": dates[-1], "text": text,
            "sources": [{"point_id": r["point_id"], "url": r["source_url"], "document": r["document"], "page": int(r["page"]),
                         "line": int(r["line"]), "text": r["quote_text"], "rating": r["rating"], "date": r["quote_date"]}
                        for r in rows]}


def with_public_quotes(env: Envelope, category: str) -> Envelope:
    """Attach the public range to a Lead time envelope: cited, in the summary when N is enough, a lower confidence and a
    warning when it is not."""
    pub = public_range(category)
    if pub is None:
        return env
    book = SourceBook()
    book.items, book._seen = list(env.sources), {}
    for s in pub["sources"]:
        s["source_id"] = book.add({"type": "web", "url": s["url"], "description": f"public quote {s['point_id']}: {s['text']}",
                                   "page": s["page"], "quote": s["text"]})
    env.result = {**(env.result or {}), "public_quotes": pub}
    env.sources = book.items
    if pub["enough"]:
        env.summary = f"{env.summary} {pub['text']}"
    else:
        env.warnings = [*env.warnings, f"Only {pub['n']} public quote(s) for {pub['family']}s: shown for reference, not relied on."]
        env.confidence = round(env.confidence * SMALL_N_FACTOR, 3)
        env.confidence_band = band(env.confidence)  # type: ignore[assignment]
    return env
