"""Long-answer composer, part 1: verified statements and the citation registry.

A `Statement` is one sentence, bullet or table row of a composed answer together with the evidence units (a decision
record sentence or one document line) it rests on. A statement is shown only when the existing verifier accepts it:
every quote matches its chunk (`match_score` >= CITATION_MATCH_THRESHOLD), every number in the statement occurs in the
cited chunks, and the output guard finds no award / approval / override wording. `Citations` hands out source ids,
reusing the ids of the sources the extractive or LLM answer already verified, so `[S#]` markers stay stable."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.rag.chunking import Chunk
from app.trust.citations import match_score
from app.trust.numbers import numbers_in
from app.trust.output_guard import check_answer

AGENT_NAMES = (("A1", "Intake"), ("A2", "Vendor trust"), ("A3", "Bid leveling"), ("A4", "Submittal check"), ("A5", "Lead time"),
               ("A6", "Global watch"), ("A7", "Delivery risk"), ("A8", "Alternatives"))
NUM_REL_TOL = 0.006  # display-precision rounding, as in the claim verifier


def agent_name(code: str | None) -> str:
    """Plain agent name for a code such as "A3_bid_leveling"."""
    return next((name for prefix, name in AGENT_NAMES if (code or "").startswith(prefix)), "Saved result")


@dataclass
class Fact:
    """One evidence unit: `quote` is the full record sentence or document line; `line` is set for documents."""

    chunk: Chunk
    quote: str
    line: int | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.chunk.id, self.quote)


@dataclass
class Statement:
    text: str
    facts: list[Fact] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)  # filled by Citations.cite
    cells: list[str] | None = None  # table row cells (the statement text is their join)


def record_fact(c: Chunk) -> Fact:
    return Fact(c, c.text)


def line_facts(c: Chunk) -> list[Fact]:
    return [Fact(c, t, n) for n, t in c.meta.get("lines", []) if t.strip()]


def _numbers_supported(text: str, facts: list[Fact]) -> bool:
    allowed = [m for f in facts for m in numbers_in(f.quote)]  # strict: the quoted unit itself, not its whole chunk
    return all(any(abs(n - m) <= max(1e-6, NUM_REL_TOL * abs(m)) for m in allowed) for n in numbers_in(text))


def statement_ok(st: Statement) -> bool:
    """The verifier's checks on one composed statement (quote match, numbers, output guard)."""
    if not st.facts or not st.text.strip():
        return False
    thr = get_settings().citation_match_threshold
    if any(match_score(f.quote, f.chunk.raw_text) < thr for f in st.facts):
        return False
    return _numbers_supported(st.text, st.facts) and not check_answer(st.text)


def _src_key(src: dict[str, Any]) -> tuple[Any, ...]:
    if src.get("type") == "document":
        return ("document", src.get("filename"), src.get("page"), src.get("line_start"))
    return ("record", src.get("agent"), src.get("quote"))


def _bbox(c: Chunk, line: int | None) -> Any:
    """The cited line's own box when known, else the chunk's (as the extractive answer does)."""
    lb = c.meta.get("line_bboxes") or {}
    return lb.get(line) or lb.get(str(line)) or c.meta.get("bbox")


def _source_of(f: Fact, sid: str) -> dict[str, Any]:
    c = f.chunk
    src: dict[str, Any] = {"id": sid, "type": c.kind, "quote": f.quote, "verified": True,
                           "match_score": round(match_score(f.quote, c.raw_text), 3)}
    if c.kind == "document":
        ln = f.line if f.line is not None else c.meta.get("line_start")
        return src | {"filename": c.meta.get("filename"), "page": c.meta.get("page"), "line_start": ln, "line_end": ln,
                      "bbox": _bbox(c, ln), "document_id": c.meta.get("document_id")}
    return src | {"agent": c.meta.get("agent"), "run_id": c.meta.get("run_id"), "description": "decision record"}


class Citations:
    """Source ids for composed statements; the answer's own verified sources keep their ids (S1..Sn)."""

    def __init__(self, sources: list[dict[str, Any]], prefix: str = "S") -> None:
        self.prefix = prefix
        self.sources = [dict(s) for s in sources]
        self._ids = {_src_key(s): s["id"] for s in self.sources}

    def cite(self, st: Statement) -> Statement:
        ids: list[str] = []
        for f in st.facts:
            sid = f"{self.prefix}{len(self.sources) + 1}"
            src = _source_of(f, sid)
            key = _src_key(src)
            if key not in self._ids:
                self._ids[key] = sid
                self.sources.append(src)
            if self._ids[key] not in ids:
                ids.append(self._ids[key])
        st.ids = ids
        return st

    def citations(self) -> list[dict[str, Any]]:
        """The UI-facing citation list: document, document id, page, lines and the verbatim quote."""
        out = []
        for s in self.sources:
            doc = s.get("filename") if s.get("type") == "document" else f"{agent_name(s.get('agent'))} saved result"
            out.append({"id": s["id"], "label": source_label(s), "bbox": s.get("bbox"), "type": s.get("type"), "document": doc,
                "document_id": s.get("document_id"),
                        "page": s.get("page"), "line_start": s.get("line_start"), "line_end": s.get("line_end"),
                        "quote": s.get("quote"), "agent": agent_name(s.get("agent")) if s.get("type") != "document" else None,
                        "verified": bool(s.get("verified"))})
        return out


def source_label(s: dict[str, Any]) -> str:
    """Reader-facing label of a source: "bid_vendor_B.pdf p.2" or "Bid leveling result"."""
    if s.get("type") == "document":
        page = s.get("page")
        return f"{s.get('filename')} p.{page}" if page else str(s.get("filename"))
    return f"{agent_name(s.get('agent'))} result"


def marks(ids: list[str]) -> str:
    return "".join(f"[{i}]" for i in ids)
