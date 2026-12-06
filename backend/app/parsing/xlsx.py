"""XLSX bids with the standard library only (A1-03): an .xlsx is a zip of XML parts, read with `zipfile` and
`xml.etree` behind explicit limits. The result is a `ParsedDocument` (one page per sheet, one line per row) so the
A3 leveling path reads it like a PDF; every cell is also kept as evidence with `source="xlsx"` and a `Sheet!A1` ref.

Safety (input is untrusted vendor content):
- zip bombs: entry count, declared and actual uncompressed size per member and in total, compression ratio;
- XML: any DOCTYPE / ENTITY declaration is rejected before parsing (no entity expansion, no external entities),
  and only UTF-8 parts are accepted (a UTF-16 part could hide a DOCTYPE from the byte check);
- member names: absolute paths, drive letters, backslashes and `..` segments are rejected;
- size of the sheet: total cell count and cell text length are capped.
"""
from __future__ import annotations
from typing import Any

import hashlib
import io
import posixpath
import re
import xml.etree.ElementTree as ET  # noqa: S405 - only used after the DOCTYPE/ENTITY gate in _xml()
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.parsing.pdf import Line, Page, ParsedDocument
from app.trust.injection import looks_like_injection

MAX_ENTRIES = 1000
MAX_MEMBER_BYTES = 16 * 1024 * 1024          # an ElementTree of a 16 MB part stays within a few hundred MB
MAX_TOTAL_UNCOMPRESSED = 40 * 1024 * 1024
MAX_RATIO = 200                       # uncompressed / compressed, checked for members over RATIO_MIN_BYTES
RATIO_MIN_BYTES = 1024 * 1024
MAX_CELLS = 200_000                   # cells and rows both count
MAX_SHEETS = 50
MAX_CELL_CHARS = 32_767               # Excel's own limit

_M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
_DECL = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)
_ENC = re.compile(rb"""^\s*<\?xml[^>]*?encoding\s*=\s*["']([A-Za-z0-9._\-]+)["']""")
_REF = re.compile(r"^([A-Z]{1,3})(\d{1,7})$")


class XlsxRejected(ValueError):
    pass


@dataclass
class XlsxLine(Line):
    cells: list[str] = field(default_factory=list)       # Sheet!A1 refs of the cells on this row


@dataclass
class XlsxDocument(ParsedDocument):
    cells: list[dict[str, Any]] = field(default_factory=list)       # {ref, sheet, cell, value, text, source: "xlsx"}


def _check_names(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    infos = z.infolist()
    if len(infos) > MAX_ENTRIES:
        raise XlsxRejected(f"workbook has too many entries ({len(infos)} > {MAX_ENTRIES})")
    total = 0
    for info in infos:
        n = info.filename
        if "\\" in n or n.startswith("/") or ":" in n or ".." in n.split("/") or "\x00" in n:
            raise XlsxRejected(f"unsafe path in workbook ({n!r})")
        total += info.file_size
        if info.file_size > MAX_MEMBER_BYTES or total > MAX_TOTAL_UNCOMPRESSED:
            raise XlsxRejected("workbook too large when uncompressed")
        if info.file_size > RATIO_MIN_BYTES and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            raise XlsxRejected(f"suspicious compression ratio in {n!r}")
    return infos


class _Reader:
    def __init__(self, z: zipfile.ZipFile):
        self.z, self.names, self.read_total = z, set(z.namelist()), 0

    def read(self, name: str) -> bytes | None:
        if name not in self.names:
            return None
        info = self.z.getinfo(name)
        with self.z.open(info) as f:
            data = f.read(min(info.file_size, MAX_MEMBER_BYTES) + 1)     # never trust the declared size
        self.read_total += len(data)
        if len(data) > info.file_size or len(data) > MAX_MEMBER_BYTES or self.read_total > MAX_TOTAL_UNCOMPRESSED:
            raise XlsxRejected("workbook too large when uncompressed")
        return data

    def xml(self, name: str) -> ET.Element | None:
        data = self.read(name)
        return None if data is None else _xml(data, name)


def _xml(data: bytes, name: str) -> ET.Element:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:64]:
        raise XlsxRejected(f"{name}: unsupported XML encoding (UTF-8 only)")
    m = _ENC.match(data)
    if m and m.group(1).lower().replace(b"_", b"-") not in (b"utf-8", b"utf8", b"us-ascii", b"ascii"):
        raise XlsxRejected(f"{name}: unsupported XML encoding (UTF-8 only)")
    if _DECL.search(data):
        raise XlsxRejected(f"{name}: DOCTYPE or entity declarations are not allowed")
    try:
        return ET.fromstring(data)  # noqa: S314 - DOCTYPE/ENTITY rejected above, so no expansion is possible
    except ET.ParseError as e:
        raise XlsxRejected(f"{name}: not well-formed XML ({e})") from None


def _text_of(el: ET.Element) -> str:
    """<si> or <is>: plain <t>, or rich-text runs <r><t>; phonetic runs (<rPh>) are skipped."""
    parts = []
    for ch in el:
        if ch.tag == f"{_M}t":
            parts.append(ch.text or "")
        elif ch.tag == f"{_M}r":
            parts += [t.text or "" for t in ch.iter(f"{_M}t")]
    return "".join(parts)[:MAX_CELL_CHARS]


def _shared(r: _Reader) -> list[str]:
    root = r.xml("xl/sharedStrings.xml")
    return [] if root is None else [_text_of(si) for si in root.iter(f"{_M}si")]


def _sheets(r: _Reader) -> list[tuple[str, str, bool]]:
    """[(sheet name, part name, hidden)] in workbook order."""
    wb = r.xml("xl/workbook.xml")
    if wb is None:
        raise XlsxRejected("not a workbook (xl/workbook.xml missing)")
    rels = {}
    rr = r.xml("xl/_rels/workbook.xml.rels")
    if rr is not None:
        for rel in rr.iter(_PKG_REL):
            tgt = rel.get("Target", "")
            part = posixpath.normpath(tgt.lstrip("/") if tgt.startswith("/") else posixpath.join("xl", tgt))
            if part.startswith("xl/") and part in r.names:
                rels[rel.get("Id")] = part
    out = []
    for i, s in enumerate(wb.iter(f"{_M}sheet"), 1):
        part = rels.get(s.get(_REL_ID)) or f"xl/worksheets/sheet{i}.xml"
        if part in r.names:
            out.append(((s.get("name") or f"Sheet{i}")[:100], part, s.get("state") in ("hidden", "veryHidden")))
    if len(out) > MAX_SHEETS:
        raise XlsxRejected(f"too many sheets ({len(out)} > {MAX_SHEETS})")
    return out


def _col(n: int) -> str:
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _value(c: ET.Element, shared: list[str]) -> Any:
    t = c.get("t", "n")
    if t == "inlineStr":
        is_ = c.find(f"{_M}is")
        return None if is_ is None else _text_of(is_)
    v = c.find(f"{_M}v")
    if v is None or v.text is None:
        return None
    raw = v.text.strip()
    if t == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            raise XlsxRejected(f"cell {c.get('r')}: bad shared string index {raw[:20]!r}") from None
    if t == "b":
        return raw == "1"
    if t in ("str", "e"):
        return v.text[:MAX_CELL_CHARS]
    try:
        num = float(raw)
    except ValueError:
        return raw[:MAX_CELL_CHARS]
    return int(num) if num.is_integer() and abs(num) < 1e15 else num


def _as_text(v: Any) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return str(v).strip()


def parse_xlsx(src: bytes | str | Path, filename: str | None = None) -> XlsxDocument:
    data = Path(src).read_bytes() if isinstance(src, (str, Path)) else src
    filename = filename or (Path(src).name if isinstance(src, (str, Path)) else "workbook.xlsx")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as e:
        raise XlsxRejected(f"not a valid .xlsx file ({e})") from None
    with z:
        _check_names(z)
        r = _Reader(z)
        sheets = _sheets(r)
        shared = _shared(r)
        pages, cells, flagged, count = [], [], [], 0
        for pno, (sname, part, hidden) in enumerate(sheets, 1):
            root = r.xml(part)
            assert root is not None
            lines: list[Line] = []
            for row_i, row in enumerate(root.iter(f"{_M}row"), 1):
                count += 1
                row_ref = row.get("r") or ""
                rowno = int(row_ref) if row_ref.isdigit() and len(row_ref) <= 7 else row_i
                row_hidden = row.get("hidden") in ("1", "true")
                texts, refs, bad_ref = [], [], None
                for col_i, c in enumerate(row.iter(f"{_M}c"), 1):
                    count += 1
                    if count > MAX_CELLS:
                        raise XlsxRejected(f"workbook has too many cells (> {MAX_CELLS})")
                    val = _value(c, shared)
                    if val is None or _as_text(val) == "":
                        continue
                    a1 = c.get("r") if _REF.match(c.get("r") or "") else f"{_col(col_i)}{rowno}"
                    ref, text = f"{sname}!{a1}", _as_text(val)
                    cells.append({"ref": ref, "sheet": sname, "cell": a1, "value": val, "text": text, "source": "xlsx"})
                    texts.append(text)
                    refs.append(ref)
                    if bad_ref is None and looks_like_injection(text):
                        bad_ref = ref
                if not texts:
                    continue
                text = " ".join(texts)
                reason = ("hidden_sheet" if hidden else "hidden_row" if row_hidden
                          else "addressed_to_ai_reviewer" if bad_ref or looks_like_injection(text) else None)
                ln = XlsxLine(pno, len(lines) + 1, text, (0.0, float(rowno), float(len(texts)), float(rowno + 1)), reason,
                              source="xlsx", cells=refs)
                lines.append(ln)
                if reason:
                    flagged.append({"document": filename, "page": pno, "line": ln.n, "text": text, "reason": reason,
                                    "action": "flag_and_ignore", "cell": bad_ref or refs[0]})
            pages.append(Page(pno, lines))
    return XlsxDocument(filename, hashlib.sha256(data).hexdigest(), pages, flagged, cells=cells)
