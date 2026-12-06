"""Structured-record handlers for Ask: counts, "each vendor", longest/cheapest and per-vendor facts are answered by
selecting decision-record sentences (rag/records.py) verbatim, so every answer still carries a verified citation."""
from __future__ import annotations

import re
from typing import Any

from app.rag.chunking import Chunk
from app.rag.vocab import CURRENCY_WORDS, GENERIC_QUESTION_WORDS

_VENDOR_PREFIX = re.compile(r"^(?P<v>.+?) (?:quoted price|validity:|delivery \d|excluded:|includes in its|is not comparable|adders:)")
_COUNT = re.compile(r"\bhow many (?:\w+ )?(bid|bids|vendor|vendors|quote|quotes|offer|offers|bidder|bidders|supplier|suppliers)\b", re.I)
_COUNT_QUALIFIED = re.compile(r"comparab|status|not |excluded|exclude|include", re.I)
_EXTREME_HI = re.compile(r"\b(longest|slowest|latest|maximum|most delayed)\b", re.I)
_EXTREME_LO = re.compile(r"\b(shortest|fastest|quickest|earliest|minimum)\b", re.I)
_EACH = re.compile(r"\b(each|every|all)\b", re.I)
_CHEAPEST = re.compile(r"\b(cheapest|lowest|least expensive|lowest[- ]priced|cheaper)\b", re.I)
_WHICH_INCLUDE = re.compile(r"\b(?:which|what|any)\b.{0,25}\b(?:bids?|vendors?|quotes?|offers?)\b.{0,25}\binclud\w*\s+(?P<what>.+?)\??$", re.I)
_RECOMMENDED = re.compile(r"\brecommended (vendor|bid|bidder|supplier)\b|\bwinning (vendor|bid)\b", re.I)
_WHICH_VENDOR = re.compile(r"\b(?:which|what|list|name)\b.{0,25}\b(?:vendors?|bids?|offers?|quotes?|bidders?|suppliers?)\b", re.I)
_OTHER_TOPIC = re.compile(r"warrant|guarantee|payment|advance|retention|penalt|liquidated|insurance|rate\b|percent|certificat|standard", re.I)
_KINDS = (  # question wording -> marker text in a vendor's decision record
    (re.compile(r"deliver|lead time|weeks|period", re.I), ("delivery ",)),
    (re.compile(r"validity|valid\b", re.I), ("validity:",)),
    (re.compile(r"freight|exclu|adder|carriage|transport|unloading", re.I), ("quoted price", "excluded:")),
    (re.compile(r"includ|scope|testing|spares|commission|\bfat\b", re.I), ("includes in its",)),
    (re.compile(r"price|total|quoted|cost|amount|leveled|levelled|currency", re.I), ("quoted price",)),
)


def _records(idx: Any) -> list[Chunk]:
    return [c for c in idx.chunks if c.kind == "record" and c.meta.get("agent", "").startswith("A3")]


def _find(recs: list[Chunk], marker: str) -> list[Chunk]:
    return [c for c in recs if marker.lower() in c.text.lower()][:1]


def _vendor_of(c: Chunk) -> str | None:
    m = _VENDOR_PREFIX.match(c.text)
    return m.group("v") if m else None


def _core(name: str) -> str:
    return re.sub(r"\s*\(.*?\)|^vendor\s+", "", name, flags=re.I).strip().lower()


def _distinct_word(name: str) -> str:
    return next((w for w in _core(name).split() if len(w) >= 4), "")


def named_vendor(recs: list[Chunk], question: str) -> str | None:
    """The vendor a question names by its full name, its core name or its first distinctive word."""
    ql = question.lower()
    for name in dict.fromkeys(v for v in map(_vendor_of, recs) if v):
        core = _core(name)
        word = _distinct_word(name)
        letter = re.match(r"vendor ([a-z0-9])\b", name.lower())
        if core and (core in ql or (word and re.search(rf"\b{re.escape(word)}\b", ql))
                     or (letter and re.search(rf"\bvendor {letter.group(1)}\b", ql))):
            return name
    return None


def vendor_token(idx: Any, question: str) -> str | None:
    """Lower-case distinctive first word of the vendor a question names (used to scope document retrieval)."""
    name = named_vendor(_records(idx), question)
    return _distinct_word(name) or None if name else None


def _vendor_facts(recs: list[Chunk], vendor: str, question: str) -> list[Chunk]:
    mine = [c for c in recs if _vendor_of(c) == vendor]
    for pat, markers in _KINDS:
        if pat.search(question):
            found = [c for c in mine if any(m in c.text.lower() for m in markers)]
            if found:
                return found[:2]
    return []


def _included(recs: list[Chunk], what: str) -> list[Chunk]:
    want = {w for w in re.findall(r"[a-z]+", what.lower()) if w not in GENERIC_QUESTION_WORDS and len(w) > 2}
    want = {w[:4] for w in want}
    if not want:
        return []
    out = []
    for c in recs:
        if "includes in its price" not in c.text:
            continue
        have = {w[:4] for w in re.findall(r"[a-z]+", c.text.lower())}
        if len(want & have) >= max(1, round(0.6 * len(want))):
            out.append(c)
    return out


def _recommended_vendor_facts(recs: list[Chunk], question: str) -> list[Chunk]:
    rec = _find(recs, "Recommended vendor:")
    m = re.match(r"Recommended vendor: (.+?) at ", rec[0].text) if rec else None
    return _vendor_facts(recs, m.group(1), question) if m else []


def _which_vendor(recs: list[Chunk], question: str) -> list[Chunk]:
    """'Which vendor ...' lists: one record per matching vendor (currency, GST basis, excluded freight)."""
    ql = question.lower()
    codes = {CURRENCY_WORDS[w] for w in re.findall(r"[a-z]+", ql) if w in CURRENCY_WORDS}
    if codes:
        return [c for c in recs if any(f"quoted price {k}".lower() in c.text.lower() for k in codes)]
    if "gst" in ql and re.search(r"includ|inclusive|exclusive", ql):
        return [c for c in recs if "quoted including gst" in c.text.lower()]
    if re.search(r"freight|carriage|transport|extra|separate|exclu", ql):
        excluded = [c for c in recs if "excluded:" in c.text]
        if re.search(r"freight|carriage|transport", ql):
            return [c for c in excluded if re.search(r"freight|carriage|transport", c.text, re.I)]
        return excluded
    return []


def _extremes(recs: list[Chunk], question: str) -> list[Chunk]:
    word = "Longest" if _EXTREME_HI.search(question) else "Shortest" if _EXTREME_LO.search(question) else ""
    if not word:
        return []
    if re.search(r"validity|valid\b", question, re.I):
        return _find(recs, f"{word} quoted price validity")
    if re.search(r"deliver|period|time|weeks", question, re.I):
        return _find(recs, f"{word} quoted delivery")
    return []


def _aggregate_rows(recs: list[Chunk], question: str) -> list[Chunk]:
    if _COUNT.search(question) and not _COUNT_QUALIFIED.search(question):
        return _find(recs, "Bids received:")
    extreme = _extremes(recs, question)
    if extreme:
        return extreme
    if _WHICH_VENDOR.search(question):
        which = _which_vendor(recs, question)
        if which:
            return which
    if _CHEAPEST.search(question):
        keys = ("Lowest quoted total", "Lowest leveled total", "Recommended vendor:")
        return [c for k in keys for c in _find(recs, k)]
    if _EACH.search(question):
        for pat, marker in ((r"status|rank|comparable|leveling|levelling", "Leveling status of each"),
                            (r"deliver|period|lead|weeks", "Delivery period of each"),
                            (r"total|price|cost|amount|leveled|levelled", "Leveled total of each")):
            if re.search(pat, question, re.I):
                return _find(recs, marker)
    return []


def structured_chunks(idx: Any, question: str) -> list[Chunk]:
    """Decision-record sentences that answer an aggregate or per-vendor question; empty when none applies."""
    recs = _records(idx)
    if not recs or _OTHER_TOPIC.search(question):
        return []
    m = _WHICH_INCLUDE.search(question)
    if m:
        return _included(recs, m.group("what"))
    if _RECOMMENDED.search(question) and re.search(r"deliver|period|lead|valid|price|total|freight", question, re.I):
        found = _recommended_vendor_facts(recs, question)
        if found:
            return found
    rows = _aggregate_rows(recs, question)
    if rows:
        return rows
    vendor = named_vendor(recs, question)
    return _vendor_facts(recs, vendor, question) if vendor else []
