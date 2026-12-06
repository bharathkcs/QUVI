"""Structure-aware chunking (spec 10.2 step 2). Suspicious lines are excluded (10.8).

- Split by section headings; target CHUNK_TARGET_TOKENS (350) with CHUNK_OVERLAP_TOKENS (50) overlap.
- A line is never split. Table rows (lines with " | " or 2+ wide column gaps) are grouped into table chunks
  rendered as markdown row groups with the header row repeated in every group; a table row is never split
  and never shares a chunk with prose.
- Every chunk keeps page, line_start, line_end, bbox and section_path ("Part 2 > 2.3 Delivery")."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.parsing.pdf import Line, ParsedDocument
from app.trust.injection import quarantine

TARGET_TOKENS, OVERLAP_TOKENS = 350, 50
_HEADING = re.compile(r"^(\d+(\.\d+)*\s+[A-Z][^:]{0,60}$|[A-Z][A-Za-z &/-]{2,40}$)")
_LEVEL = re.compile(r"^(\d+(?:\.\d+)*)\s")
_TABLE_ROW = re.compile(r"\s\|\s|\S\s{3,}\S.*\S\s{3,}\S")


@dataclass
class Chunk:
    id: str
    kind: str                     # document | record
    text: str
    meta: dict[str, Any] = field(default_factory=dict)   # filename, page, line_start, line_end, bbox, section_path, vendor, agent...

    @property
    def raw_text(self) -> str:
        """Original line text (tables are rendered as markdown in `text`)."""
        return self.meta.get("raw") or self.text


def _tokens(s: str) -> int:
    return len(s.split())


def is_table_row(text: str) -> bool:
    return bool(_TABLE_ROW.search(text))


def _cells(text: str) -> list[str]:
    parts = [c.strip() for c in (text.split("|") if "|" in text else re.split(r"\s{3,}", text))]
    return [c for c in parts if c]


def _md_row(text: str) -> str:
    return "| " + " | ".join(_cells(text)) + " |"


def _section_path(stack: list[tuple[int, str]]) -> str:
    return " > ".join(t for _, t in stack)


def _split_table(doc: ParsedDocument, doc_id: str, table: list[Line], path: str, extra: dict[str, Any] | None,
                 out: list[Chunk], target: int) -> None:
    """Table chunks of about `target` tokens, each repeating the header row."""
    header, rows = table[0], table[1:] or []
    group: list[Line] = []
    n = _tokens(header.text)
    for r in rows:
        if group and n + _tokens(r.text) > target:
            out.append(_mk_table(doc, doc_id, header, group, path, extra, len(out)))
            group = []
            n = _tokens(header.text)
        group.append(r)
        n += _tokens(r.text)
    out.append(_mk_table(doc, doc_id, header, group, path, extra, len(out)))


def _push_heading(stack: list[tuple[int, str]], text: str) -> None:
    """Keep the section stack: a heading closes every open section at its level or deeper."""
    m = _LEVEL.match(text)
    level = len(m.group(1).split(".")) if m else 1
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, text))


def _overlap_tail(buf: list[Line], overlap: int) -> list[Line]:
    """The last lines of a full chunk (at least `overlap` tokens) carried into the next one."""
    keep: list[Line] = []
    n = 0
    for x in reversed(buf):
        n += _tokens(x.text)
        keep.insert(0, x)
        if n >= overlap:
            break
    return keep


class _PageChunker:
    """Mutable chunking state shared across pages (heading stack, output) with per-page buffers."""

    def __init__(self, doc: ParsedDocument, doc_id: str, extra: dict[str, Any] | None, target: int, overlap: int) -> None:
        self.doc, self.doc_id, self.extra = doc, doc_id, extra
        self.target, self.overlap = target, overlap
        self.out: list[Chunk] = []
        self.stack: list[tuple[int, str]] = []
        self.buf: list[Line] = []
        self.table: list[Line] = []

    def _emit_buf(self) -> None:
        self.out.append(_mk(self.doc, self.doc_id, self.buf, _section_path(self.stack), self.extra, len(self.out)))

    def _flush_table(self) -> None:
        if not self.table:
            return
        _split_table(self.doc, self.doc_id, self.table, _section_path(self.stack), self.extra, self.out, self.target)
        self.table = []

    def _close_table(self) -> None:
        # a table needs 2+ consecutive rows; a lone column-gap line (e.g. "Ref: ..   To: ..") stays prose, so a
        # letterhead is not split into fragments that lose the document title
        if len(self.table) >= 2:
            if self.buf:
                self._emit_buf()
                self.buf = []
            self._flush_table()
        else:
            self.buf.extend(self.table)
            self.table = []

    def _add_line(self, ln: Line) -> None:
        if is_table_row(ln.text):
            self.table.append(ln)
            return
        self._close_table()
        if _HEADING.match(ln.text) and not ln.text.endswith("."):
            if self.buf:
                self._emit_buf()
                self.buf = []
            _push_heading(self.stack, ln.text)
        self.buf.append(ln)
        if sum(_tokens(x.text) for x in self.buf) >= self.target:
            self._emit_buf()
            self.buf = _overlap_tail(self.buf, self.overlap)

    def add_page(self, page_number: int) -> None:
        self.buf = []
        self.table = []
        lines = [l for l in self.doc.logical_lines() if l.page == page_number]  # wrapped "price:" lines joined; suspicious dropped
        lines, flagged = _quarantine_lines(self.doc, lines)  # Ask-03: injected sentences removed, not the line
        first_chunk = len(self.out)
        for ln in lines:
            self._add_line(ln)
        self._close_table()
        if self.buf:
            self._emit_buf()
        _attach_quarantined(self.out[first_chunk:], flagged)


def chunk_document(doc: ParsedDocument, doc_id: str, extra: dict[str, Any] | None = None) -> list[Chunk]:
    s = get_settings()
    target, overlap = s.chunk_target_tokens or TARGET_TOKENS, s.chunk_overlap_tokens or OVERLAP_TOKENS
    chunker = _PageChunker(doc, doc_id, extra, target, overlap)
    for page in doc.pages:
        chunker.add_page(page.number)
    return chunker.out


def _quarantine_lines(doc: ParsedDocument, lines: list[Line]) -> tuple[list[Line], list[dict[str, Any]]]:
    kept, flagged = [], []
    for ln in lines:
        clean, hits = quarantine(ln.text)
        if not hits:
            kept.append(ln)
            continue
        flagged += [{"filename": doc.filename, "page": ln.page, "line": ln.n, "bbox": list(ln.bbox), **h} for h in hits]
        if clean.strip():
            kept.append(Line(ln.page, ln.n, clean, ln.bbox, ln.suspicious, ln.n_end))
    return kept, flagged


def _attach_quarantined(chunks: list[Chunk], flagged: list[dict[str, Any]]) -> None:
    """Each quarantined sentence is reported on the chunk that covers its line (else the page's nearest chunk)."""
    if not chunks:
        return
    for f in flagged:
        covering = [c for c in chunks if c.meta["line_start"] <= f["line"] <= c.meta["line_end"]]
        target = covering[0] if covering else min(chunks, key=lambda c: abs(c.meta["line_start"] - f["line"]))
        target.meta.setdefault("quarantined", []).append(f)


def _bbox(lines: list[Line]) -> list[float]:
    return [min(l.bbox[0] for l in lines), min(l.bbox[1] for l in lines), max(l.bbox[2] for l in lines), max(l.bbox[3] for l in lines)]


def _mk(doc: ParsedDocument, doc_id: str, lines: list[Line], section: Any, extra: dict[str, Any] | None, i: Any) -> Chunk:
    return Chunk(f"{doc_id}:{i}", "document", "\n".join(l.text for l in lines),
                 {"filename": doc.filename, "page": lines[0].page, "line_start": lines[0].n, "line_end": lines[-1].n,
                  "bbox": _bbox(lines), "section_path": section, "lines": [(l.n, l.text) for l in lines],
                  "line_bboxes": {l.n: list(l.bbox) for l in lines}, **(extra or {})})


def _mk_table(doc: ParsedDocument, doc_id: str, header: Line, rows: list[Line], section: Any, extra: dict[str, Any] | None, i: Any) -> Chunk:
    sep = "| " + " | ".join("---" for _ in _cells(header.text)) + " |"
    md = "\n".join([_md_row(header.text), sep] + [_md_row(r.text) for r in rows])
    allr = [header] + rows
    return Chunk(f"{doc_id}:{i}", "document", md,
                 {"filename": doc.filename, "page": allr[0].page, "line_start": min(l.n for l in allr), "line_end": max(l.n for l in allr),
                  "bbox": _bbox(allr), "section_path": section, "table": True, "raw": "\n".join(l.text for l in allr),
                  "lines": [(l.n, l.text) for l in allr], "line_bboxes": {l.n: list(l.bbox) for l in allr}, **(extra or {})})
