"""Ask with a model (ask.answer v2.0): a chat-style markdown answer to the exact question, checked line by line.

Context: every saved result (decision record) in scope, grouped per assistant and subject, so the model always has
each bid's price, items left out, leveled total, delivery, warranty, validity, trust label and flags, plus the
retrieved document lines. Each block has an id (S1, S2 ...) the model cites inline.

Checks (10.6, on the model's own text; nothing is replaced by a template):
- a citation must name a source that was in the context (unknown ids are dropped);
- every number in a sentence, list item or table row must occur in the sources it cites (or in the context when it
  cites none);
- no model number, link or amount that is not in the context (fabrication guard);
- no award / approval wording (output guard).
A line that fails is removed and counted. When nothing is left, or more than half was removed, the caller falls back
to the summary from the records and says why. Cited ids are renumbered S1..Sn in order of first use."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any

from app.rag.chunking import Chunk
from app.rag.compose_facts import agent_name
from app.trust.fabrication import unsupported_tokens
from app.trust.numbers import numbers_in
from app.trust.output_guard import check_answer

if TYPE_CHECKING:
    from app.rag.ask import Index

FACTS_TOKEN_BUDGET = 7000
DOCS_TOKEN_BUDGET = 3000
NUMBER_TOLERANCE = 0.006            # display-precision rounding, as in the claim verifier
MAX_QUOTE_LINES = 3
REPAIR_MIN_FIT = 0.4               # share of a line's content words a block must contain to be its source
REPAIR_KEEP_RATIO = 0.75           # a cited block this close to the best fit is kept as it is
REPAIR_REPLACE_BELOW = 0.3         # a cited block below this fit is replaced (above it the best block is added)
_GENERIC = frozenset("vendor vendors synthetic price prices bid bids with from that this which their there have will about only also "
                     "need needs before after must should could would".split())
FALLBACK_NOTICE = "AI unavailable, showing a summary from the records."
UNVERIFIED_NOTICE = "The AI answer could not be checked against your documents, so this is a summary from the records."

_TAG = re.compile(r"\[(S\d+)\]")
_MULTI_TAG = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)+)\]")
_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*\"(])")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_WORD = re.compile(r"[a-z0-9]{3,}")
_LOOSE_LIST = re.compile(r"^([ \t]*(?:[-*•]|\d+[.)])[ \t].*)\n[ \t]*\n(?=[ \t]*(?:[-*•]|\d+[.)])[ \t])", re.M)


@dataclass
class Block:
    """One <source> block of the context."""
    sid: str
    kind: str                       # record | document
    label: str
    text: str
    chunks: list[Chunk] = field(default_factory=list)

    @cached_property
    def words(self) -> frozenset[str]:
        return frozenset(content_words(self.text))


@dataclass
class Checked:
    markdown: str
    units: int = 0
    removed: list[dict[str, Any]] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    repaired: list[dict[str, Any]] = field(default_factory=list)


# ------------------------------------------------------------------------------------------------ context
def _tokens(s: str) -> int:
    return int(len(s.split()) * 1.33) + 1


def _record_groups(idx: Index, scope: dict[str, Any] | None) -> list[list[Chunk]]:
    """Saved results in scope, one group per assistant and subject (vendor, item ...), in index order."""
    from app.rag.ask import _in_scope

    groups: dict[tuple[str, str], list[Chunk]] = {}
    for c in idx.chunks:
        if c.kind == "record" and _in_scope(c, scope):
            groups.setdefault((str(c.meta.get("agent", ""))[:2], str(c.meta.get("subject") or "")), []).append(c)
    return list(groups.values())


def _record_label(g: list[Chunk]) -> str:
    subject = str(g[0].meta.get("subject") or "").partition(":")[2]
    return f"saved result {agent_name(g[0].meta.get('agent'))}" + (f" ({subject})" if subject else "")


def build_context(idx: Index, hits: list[dict[str, Any]], scope: dict[str, Any] | None) -> list[Block]:
    """Saved results first (groups the retrieval hit go first), then the retrieved document chunks by score."""
    hit_ids = {idx.chunks[h["i"]].id for h in hits}
    groups = sorted(_record_groups(idx, scope), key=lambda g: not any(c.id in hit_ids for c in g))
    out: list[Block] = []
    used = 0
    for g in groups:
        text = "\n".join(c.text for c in g)
        if used + _tokens(text) > FACTS_TOKEN_BUDGET and out:
            continue
        used += _tokens(text)
        out.append(Block(f"S{len(out) + 1}", "record", _record_label(g), text, g))
    used = 0
    for h in sorted(hits, key=lambda h: -h["rerank"]):
        c = idx.chunks[h["i"]]
        if c.kind == "record" or used + _tokens(c.raw_text) > DOCS_TOKEN_BUDGET:
            continue
        used += _tokens(c.raw_text)
        out.append(Block(f"S{len(out) + 1}", "document", str(c.meta.get("filename") or "document"), c.raw_text, [c]))
    return out


def _source_blocks(ctx: list[Block]) -> list[Any]:
    from app.llm.router import Source
    from app.rag.answer import _source_for

    return [Source(b.sid, b.text, b.label) if b.kind == "record" else _source_for(b.sid, b.chunks[0]) for b in ctx]


def generate(idx: Index, question: str, hits: list[dict[str, Any]], history: dict[str, Any] | None,
             scope: dict[str, Any] | None, calls: list[Any]) -> tuple[Any, list[Block]] | None:
    """The model's AskMarkdown answer and its context; None when no model ran (unavailable, failed, over budget)."""
    from app.llm import router

    ctx = build_context(idx, hits, scope)
    if not ctx:
        return None
    hist = history or {}
    res = router.try_complete("ask.answer", {"question": question, "summary": hist.get("summary") or "", "turns": hist.get("turns") or []},
                              sources=_source_blocks(ctx), cacheable=not hist.get("turns"))
    if res is None:
        return None
    calls.append(res)
    return res.data, ctx


# ------------------------------------------------------------------------------------------------ checks
def normalise_tags(md: str) -> str:
    """"[S2, S5]" -> "[S2][S5]"."""
    return _MULTI_TAG.sub(lambda m: "".join(f"[{x.strip()}]" for x in re.split(r"[,;]", m.group(1))), md)


def _supported(n: float, allowed: list[float]) -> bool:
    return any(abs(n - a) <= max(NUMBER_TOLERANCE, NUMBER_TOLERANCE * abs(a)) for a in allowed)


def unit_problem(unit: str, by_id: dict[str, Block], corpus: str) -> str | None:
    """Why one sentence, list item or table row may not be shown (None = it passes)."""
    body = _MARKER.sub("", _TAG.sub("", unit)).strip()
    if check_answer(body):
        return "award or approval wording"
    cited = [by_id[i].text for i in _TAG.findall(unit) if i in by_id]
    allowed = numbers_in("\n".join(cited) if cited else corpus)
    bad = [n for n in numbers_in(body) if not _supported(n, allowed)]
    if bad:
        return "a number that is not in its sources: " + ", ".join(f"{n:g}" for n in bad)
    fab = unsupported_tokens(body, corpus)
    return "not in the sources: " + ", ".join(fab) if fab else None


def content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) >= 4 and w not in _GENERIC}


def _with_tag(unit: str, sid: str) -> str:
    """The unit with one more citation: inside the last table cell, or before the sentence's closing stop."""
    s, tag = unit.rstrip(), f"[{sid}]"
    if s.endswith("|"):
        return f"{s[:-1].rstrip()} {tag} |"
    return f"{s[:-1]} {tag}{s[-1]}" if s[-1:] in ".!?" else f"{s} {tag}"


def repair_citations(unit: str, by_id: dict[str, Block], res: Checked) -> str:
    """A line that cites nothing, or cites a block that hardly matches its words, gets the block that does match (recorded)."""
    words = content_words(_MARKER.sub("", _TAG.sub("", unit)))
    if len(words) < 2 or not by_id:
        return unit
    fit = {sid: len(words & b.words) / len(words) for sid, b in by_id.items()}
    best = max(fit, key=lambda k: fit[k])
    cited = [i for i in dict.fromkeys(_TAG.findall(unit)) if i in by_id]
    top = max((fit[i] for i in cited), default=0.0)
    if fit[best] < REPAIR_MIN_FIT or best in cited or (cited and top >= REPAIR_KEEP_RATIO * fit[best]):
        return unit
    fixed = re.sub(r"\s+([.!?|])", r" \1" if unit.rstrip().endswith("|") else r"\1", _TAG.sub("", unit)).rstrip() \
        if cited and top < REPAIR_REPLACE_BELOW else unit
    fixed = _with_tag(fixed, best)
    res.repaired.append({"text": _TAG.sub("", unit).strip(), "cited": cited, "now": _TAG.findall(fixed)})
    return fixed


def _drop_unknown_tags(unit: str, by_id: dict[str, Block]) -> str:
    return _TAG.sub(lambda m: m.group(0) if m.group(1) in by_id else "", unit)


def _check_unit(unit: str, by_id: dict[str, Block], corpus: str, res: Checked) -> str | None:
    """The unit with unknown citations dropped, or None when it fails a check (recorded in `res`)."""
    unit = _drop_unknown_tags(unit, by_id)
    if not unit.strip():
        return unit
    res.units += 1
    unit = repair_citations(unit, by_id, res)
    why = unit_problem(unit, by_id, corpus)
    if why:
        res.removed.append({"text": _TAG.sub("", unit).strip(), "reason": why})
        return None
    res.kept.append(unit)
    return unit


def _check_paragraph(line: str, by_id: dict[str, Block], corpus: str, res: Checked) -> str | None:
    kept = [u for s in _SENTENCE.split(line.strip()) if (u := _check_unit(s, by_id, corpus, res)) is not None]
    return " ".join(kept) if kept else None


def _is_header(lines: list[str], i: int) -> bool:
    return "|" in lines[i] and i + 1 < len(lines) and bool(_TABLE_SEP.match(lines[i + 1]))


def _drop_empty_tables(lines: list[str]) -> list[str]:
    """A table whose every row was removed loses its header and rule too."""
    out: list[str] = []
    for i, line in enumerate(lines):
        if _is_header(lines, i) and not (i + 2 < len(lines) and "|" in lines[i + 2] and not _TABLE_SEP.match(lines[i + 2])):
            continue
        if _TABLE_SEP.match(line) and (not out or "|" not in out[-1]):
            continue
        out.append(line)
    return out


def check_markdown(md: str, ctx: list[Block]) -> Checked:
    """Run every check on each sentence, list item and table row; failing ones are removed."""
    by_id = {b.sid: b for b in ctx}
    corpus = "\n".join(b.text for b in ctx)
    res = Checked("")
    lines = normalise_tags(md).replace("\r\n", "\n").split("\n")
    out: list[str] = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#") or _TABLE_SEP.match(s) or _is_header(lines, i):
            out.append(line)
            continue
        if "|" in s or _MARKER.match(s):
            kept = _check_unit(line, by_id, corpus, res)
        else:
            kept = _check_paragraph(line, by_id, corpus, res)
        if kept is not None:
            out.append(kept)
    res.markdown = tighten_lists(re.sub(r"\n{3,}", "\n\n", "\n".join(_drop_empty_tables(out))).strip())
    return res


def tighten_lists(md: str) -> str:
    """Blank lines between list items removed, so "1. ... <blank> 2. ..." stays one numbered list."""
    while True:
        tight = _LOOSE_LIST.sub(r"\1\n", md)
        if tight == md:
            return md
        md = tight


# ------------------------------------------------------------------------------------------------ sources
def renumber(md: str) -> tuple[str, list[str]]:
    """Cited ids renumbered S1..Sn in order of first use. Returns (markdown, old ids in new order)."""
    order: list[str] = list(dict.fromkeys(_TAG.findall(md)))
    new = {old: f"S{i + 1}" for i, old in enumerate(order)}
    return _TAG.sub(lambda m: f"[{new[m.group(1)]}]", md), order


def _score(line: str, unit: str) -> float:
    nums = numbers_in(unit)
    hit_nums = sum(1 for n in numbers_in(line) if _supported(n, nums))
    words = set(_WORD.findall(unit.lower()))
    return 2.0 * hit_nums + len(words & set(_WORD.findall(line.lower()))) / max(len(words), 1)


def best_lines(text: str, units: list[str]) -> list[str]:
    """The source lines that back the units citing it (one per unit, at most MAX_QUOTE_LINES)."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    picked: list[str] = []
    for u in units:
        top = max(lines, key=lambda ln: _score(ln, u), default="")
        if top and top not in picked:
            picked.append(top)
    return picked[:MAX_QUOTE_LINES] or lines[:1]


def source_entry(new_id: str, b: Block, units: list[str]) -> dict[str, Any]:
    """The UI source for one cited block: the backing line(s) as the quote, with file, page and line for documents."""
    from app.rag.answer import _best_line, _line_bbox

    quote = " ".join(best_lines(b.text, units))
    c = b.chunks[0]
    src: dict[str, Any] = {"id": new_id, "type": b.kind, "quote": quote, "verified": True}
    if b.kind == "document":
        ln = _best_line(c, quote) or c.meta.get("line_start")
        return src | {"filename": c.meta.get("filename"), "page": c.meta.get("page"), "line_start": ln, "line_end": ln,
                      "bbox": _line_bbox(c, ln), "document_id": c.meta.get("document_id")}
    return src | {"agent": c.meta.get("agent"), "run_id": c.meta.get("run_id"), "description": "decision record"}


def sources_for(checked: Checked, ctx: list[Block]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """(renumbered markdown, sources, claims) for a checked answer."""
    by_id = {b.sid: b for b in ctx}
    md, order = renumber(checked.markdown)
    new = {old: f"S{i + 1}" for i, old in enumerate(order)}
    sources = [source_entry(new[old], by_id[old], [u for u in checked.kept if f"[{old}]" in u]) for old in order]
    claims = [{"text": _MARKER.sub("", _TAG.sub("", u)).strip(), "source_ids": [new[i] for i in dict.fromkeys(_TAG.findall(u))],
               "quote": ""} for u in checked.kept if _TAG.search(u)]
    quotes = {s["id"]: s["quote"] for s in sources}
    for cl in claims:
        cl["quote"] = quotes[cl["source_ids"][0]]
    return md, sources, claims


# ------------------------------------------------------------------------------------------------ payload
def _abstained(idx: Index, data: Any, hits: list[dict[str, Any]], calls: list[Any], extra: dict[str, Any]) -> dict[str, Any]:
    from app.rag.answer import _confidence, _technical

    reason = (data.abstain_reason or "").strip() or "The sources do not answer this."
    return {"answer": f"I couldn't find this in your documents. {reason}", "abstain": True, "abstain_reason": reason, "claims": [],
            "sources": [], "status": "abstained", "confidence": _confidence(0, 0, hits, "llm"), "follow_ups": list(data.follow_ups),
            "grounding_report": {"status": "abstained", "generator": "llm_markdown", "reason": reason},
            "llm_call_ids": [c.call_id for c in calls if c.call_id], "technical": _technical(calls[-1].model, calls, hits, idx, extra)}


def _answered(idx: Index, data: Any, checked: Checked, ctx: list[Block], hits: list[dict[str, Any]], calls: list[Any],
              extra: dict[str, Any]) -> dict[str, Any]:
    from app.rag.answer import _confidence, _technical

    md, sources, claims = sources_for(checked, ctx)
    n = len(checked.removed)
    line = (f"All {checked.units} statements checked against the sources" if not n
            else f"{n} statement{'s' if n > 1 else ''} could not be checked and {'were' if n > 1 else 'was'} removed")
    return {"answer": md, "abstain": False, "claims": claims, "sources": sources, "follow_ups": list(data.follow_ups),
            "status": "partially_verified" if n else "answered", "confidence": _confidence(len(checked.kept), checked.units, hits, "llm"),
            "grounding_report": {"status": line, "generator": "llm_markdown", "claims_checked": checked.units, "removed": n,
                                 "removed_lines": checked.removed, "citations_repaired": checked.repaired},
            "llm_call_ids": [c.call_id for c in calls if c.call_id], "technical": _technical(calls[-1].model, calls, hits, idx, extra)}


def answer(idx: Index, question: str, hits: list[dict[str, Any]], history: dict[str, Any] | None, scope: dict[str, Any] | None,
           calls: list[Any], queries: list[str]) -> tuple[dict[str, Any] | None, str]:
    """(payload, "") for a checked model answer; (None, notice) when the summary from the records must be shown instead."""
    import logging

    got = generate(idx, question, hits, history, scope, calls)
    if got is None:
        return None, FALLBACK_NOTICE
    data, ctx = got
    extra = {"queries": queries, "context_order": [b.sid for b in ctx], "context_blocks": [{"id": b.sid, "kind": b.kind, "label": b.label}
                                                                                          for b in ctx]}
    if data.abstain:
        return _abstained(idx, data, hits, calls, extra), ""
    checked = check_markdown(data.answer_markdown, ctx)
    if not checked.kept or len(checked.removed) > checked.units / 2:
        logging.getLogger("rag").warning("ask answer failed its checks (%d of %d removed): %s", len(checked.removed), checked.units,
                                         checked.removed[:3])
        return None, UNVERIFIED_NOTICE
    return _answered(idx, data, checked, ctx, hits, calls, extra), ""
