"""A3-13 bid-rigging screen (IMPROVEMENT_PLAN section 4). Flag only, never an automatic reject.

A pair of vendors is reported only when at least two independent signals agree:
- IDENTICAL_LINE_PRICES   the same amount on >= 50% of the line items both priced (and >= 3 lines);
- SHARED_UNUSUAL_TEXT     a misspelt / variant word that both use and no other bid uses, while another bid
                          (or the RFQ) uses the common spelling ("aproved" vs "approved");
- SHARED_SENTENCE        a long sentence (>= 9 words) that both bids contain word for word and no other bid or the RFQ has
                          (a shared template or a shared author, not a legal term every vendor repeats);
- SHARED_CONTACT          the same phone number, the same non-webmail e-mail domain;
- COVER_BID_PATTERN       every other bid sits 8-15% above the lowest, within 3% of each other (group signal,
                          attached to each pair of the non-lowest bidders);
- ROTATION                past awards among the same vendors rotate with no repeat winner (needs history).

Input per bid: {"vendor", "lines": [(key, amount)], "text", "total"}. Deterministic; no model.
"""
from __future__ import annotations
from typing import Any

import itertools
import re
from collections import Counter

from rapidfuzz.distance import Levenshtein

MIN_SIGNALS = 2
IDENTICAL_SHARE = 0.5
IDENTICAL_MIN_LINES = 3
COVER_LOW, COVER_HIGH, COVER_SPREAD = 0.08, 0.15, 0.03
_WEBMAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com", "icloud.com", "proton.me"}
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s-]{8,}\d)(?!\d)")
_WORD = re.compile(r"[a-z]{6,}")
_NONDIGIT = re.compile(r"\D")
_SENTENCE_SPLIT = re.compile(r"(?<=[.;!?])\s+|\n+")
MIN_SENTENCE_WORDS = 9


def _identical(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any] | None:
    pa, pb = dict(a.get("lines") or []), dict(b.get("lines") or [])
    shared = [k for k in pa if k in pb]
    same = [k for k in shared if abs(pa[k] - pb[k]) < 0.5]
    if len(same) >= IDENTICAL_MIN_LINES and len(same) >= IDENTICAL_SHARE * len(shared):
        return {"type": "IDENTICAL_LINE_PRICES", "evidence": [f"{len(same)} of {len(shared)} line prices identical"] + same[:5]}
    return None


def _words(text: str) -> Counter[str]:
    return Counter(_WORD.findall((text or "").lower()))


def _unusual(a: dict[str, Any], b: dict[str, Any], others: list[dict[str, Any]], reference: str) -> dict[str, Any] | None:
    wa, wb = _words(a.get("text", "")), _words(b.get("text", ""))
    rest: Counter[str] = Counter()
    for o in others:
        rest.update(_words(o.get("text", "")))
    corpus = rest + _words(reference)
    found = []
    for w in sorted(set(wa) & set(wb)):
        if w in rest:
            continue
        variant = next((c for c in corpus if c != w and 0 < Levenshtein.distance(c, w) <= 2 and abs(len(c) - len(w)) <= 2), None)
        if variant:
            found.append(f"'{w}' (others write '{variant}')")
    return {"type": "SHARED_UNUSUAL_TEXT", "evidence": found[:5]} if found else None


def _sentences(text: str) -> set[str]:
    out = set()
    for raw in _SENTENCE_SPLIT.split(text or ""):
        norm = " ".join(re.sub(r"[^a-z0-9 ]+", " ", raw.lower()).split())
        if len(norm.split()) >= MIN_SENTENCE_WORDS and not re.search(r"\d{3,}", norm):
            out.add(norm)
    return out


def _shared_sentence(a: dict[str, Any], b: dict[str, Any], others: list[dict[str, Any]], reference: str) -> dict[str, Any] | None:
    shared = _sentences(a.get("text", "")) & _sentences(b.get("text", ""))
    elsewhere = _sentences(reference).union(*(_sentences(o.get("text", "")) for o in others))
    found = sorted(shared - elsewhere)
    return {"type": "SHARED_SENTENCE", "evidence": [f"'{x[:90]}'" for x in found[:3]]} if found else None


def _contacts(text: str) -> set[str]:
    out = {f"email domain {d.lower()}" for d in _EMAIL.findall(text or "") if d.lower() not in _WEBMAIL}
    out |= {"phone " + _NONDIGIT.sub("", p)[-10:] for p in _PHONE.findall(text or "")}
    return out


def _shared_contact(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any] | None:
    shared = sorted(_contacts(a.get("text", "")) & _contacts(b.get("text", "")))
    return {"type": "SHARED_CONTACT", "evidence": shared} if shared else None


def _cover_pairs(bids: list[dict[str, Any]]) -> set[tuple[str, str]]:
    priced = sorted((b for b in bids if b.get("total")), key=lambda b: b["total"])
    if len(priced) < 3:
        return set()
    low = priced[0]["total"]
    ratios = [b["total"] / low - 1 for b in priced[1:]]
    if all(COVER_LOW <= r <= COVER_HIGH for r in ratios) and max(ratios) - min(ratios) <= COVER_SPREAD:
        names = sorted(b["vendor"] for b in priced[1:])
        return set(itertools.combinations(names, 2))
    return set()


def _rotation_pairs(bids: list[dict[str, Any]], history: list[dict[str, Any]] | None) -> set[tuple[str, str]]:
    names = {b["vendor"] for b in bids}
    past = [h["winner"] for h in (history or []) if h.get("winner") in names]
    if len(past) >= 3 and len(set(past)) == len(past):
        return set(itertools.combinations(sorted(set(past)), 2))
    return set()


def collusion_screen(bids: list[dict[str, Any]], reference_text: str = "", history: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """[{"vendors": [a, b], "signals": [{"type", "evidence"}]}] for pairs with >= 2 signals."""
    cover, rotation = _cover_pairs(bids), _rotation_pairs(bids, history)
    out = []
    for a, b in itertools.combinations(sorted(bids, key=lambda x: x["vendor"]), 2):
        others = [o for o in bids if o is not a and o is not b]
        sig = [s for s in (_identical(a, b), _unusual(a, b, others, reference_text), _shared_contact(a, b),
                           _shared_sentence(a, b, others, reference_text)) if s]
        pair = (a["vendor"], b["vendor"])
        if pair in cover:
            sig.append({"type": "COVER_BID_PATTERN", "evidence": ["all other bids 8-15% above the lowest, in lockstep"]})
        if pair in rotation:
            sig.append({"type": "ROTATION", "evidence": ["past awards rotate among these vendors"]})
        if len(sig) >= MIN_SIGNALS:
            out.append({"vendors": list(pair), "signals": sig})
    return out
