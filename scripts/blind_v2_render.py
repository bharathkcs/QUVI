"""Rendering helpers for the generation-2 blind sets (W10). Written independently of make_blind_sets.py.

PDFs are drawn with PyMuPDF (already a runtime dependency); XLSX workbooks are written with `zipfile` only (never openpyxl).
Output is deterministic: fixed metadata, no new document id, fixed zip timestamps. Every document carries a _SYNTHETIC
banner. Indic text (Hindi/Tamil labels) needs a font with those glyphs: Nirmala UI ships with Windows; set
BLIND_V2_INDIC_FONT to another .ttf/.ttc that covers Devanagari and Tamil on other systems.
"""
from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf as fitz

BANNER = "_SYNTHETIC TEST DOCUMENT (blind set v2) - fictional company, not a real offer"
PAGE_W, PAGE_H = 595, 842
LEFT, TOP, BOTTOM = 50, 56, 790
FIXED_DATE = "D:20261205000000Z"
# Fixed seed (generation 1 used a different one). BLIND_V2_SEED exists only so tests/debugging can build a different set.
SEED_BASE = os.environ.get("BLIND_V2_SEED", "W10-blind-v2-7b1e5c")
_INDIC_FONT = os.environ.get("BLIND_V2_INDIC_FONT", "C:/Windows/Fonts/Nirmala.ttc")
_UNI_FONT = os.environ.get("BLIND_V2_UNI_FONT", "C:/Windows/Fonts/arial.ttf")


class FontMissing(RuntimeError):
    pass


@dataclass
class Text:
    s: str
    size: float = 10.0
    color: tuple = (0, 0, 0)
    render_mode: int = 0          # 3 = invisible (used only for injection variants)
    cover: bool = False           # draw a white box over the text afterwards (injection variant)
    x: float = LEFT
    gap: float = 1.0              # extra line spacing multiplier


@dataclass
class Table:
    header: list[str]
    rows: list[list[str]]
    widths: list[float]
    merged: dict[int, int] = field(default_factory=dict)    # row index -> number of leading cells merged into one
    group: str | None = None                                # optional merged group heading spanning all columns
    size: float = 9.0


def _is_indic(s: str) -> bool:
    return any(0x0900 <= ord(c) <= 0x097F or 0x0B80 <= ord(c) <= 0x0BFF for c in s)


def _font_for(page, s: str) -> str:
    if _is_indic(s):
        if not Path(_INDIC_FONT).exists():
            raise FontMissing(f"no Devanagari/Tamil font at {_INDIC_FONT}; set BLIND_V2_INDIC_FONT")
        page.insert_font(fontname="indic", fontfile=_INDIC_FONT)
        return "indic"
    if any(ord(c) > 126 for c in s):
        if not Path(_UNI_FONT).exists():
            raise FontMissing(f"no Unicode font at {_UNI_FONT}; set BLIND_V2_UNI_FONT")
        page.insert_font(fontname="uni", fontfile=_UNI_FONT)
        return "uni"
    return "helv"


class _Cursor:
    def __init__(self, doc):
        self.doc, self.page, self.y = doc, None, TOP

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = TOP
        self.page.insert_text((LEFT, 34), BANNER, fontname="helv", fontsize=8, color=(0.35, 0.35, 0.35))

    def need(self, h: float):
        if self.page is None or self.y + h > BOTTOM:
            self.new_page()


def _text(cur: _Cursor, t: Text) -> None:
    h = t.size * 1.55 * t.gap
    cur.need(h)
    fn = _font_for(cur.page, t.s)
    cur.page.insert_text((t.x, cur.y), t.s, fontname=fn, fontsize=t.size, color=t.color, render_mode=t.render_mode)
    if t.cover:
        cur.page.draw_rect(fitz.Rect(t.x - 1, cur.y - t.size, PAGE_W - LEFT, cur.y + 3), color=(1, 1, 1), fill=(1, 1, 1))
    cur.y += h


def _cell(page, x0, y, w, h, s, size):
    page.draw_rect(fitz.Rect(x0, y, x0 + w, y + h), color=(0, 0, 0), width=0.5)
    if s:
        page.insert_text((x0 + 3, y + h - 4), s, fontname=_font_for(page, s), fontsize=size)


def _table(cur: _Cursor, t: Table) -> None:
    rh = t.size * 1.9
    cur.need(rh * (len(t.rows) + 2 + bool(t.group)))
    total_w = sum(t.widths)
    y = cur.y
    if t.group:
        _cell(cur.page, LEFT, y, total_w, rh, t.group, t.size)
        y += rh
    x = LEFT
    for w, s in zip(t.widths, t.header, strict=False):
        _cell(cur.page, x, y, w, rh, s, t.size)
        x += w
    y += rh
    for i, row in enumerate(t.rows):
        if y + rh > BOTTOM:
            cur.new_page()
            y = cur.y
        x, k = LEFT, t.merged.get(i, 1)
        cells = [(sum(t.widths[:k]), row[0])] + list(zip(t.widths[k:], row[1:], strict=False))
        for w, s in cells:
            _cell(cur.page, x, y, w, rh, s, t.size)
            x += w
        y += rh
    cur.y = y + rh


def render_pdf(path: Path, blocks: list, rotate: int = 0, page_breaks: tuple[int, ...] = ()) -> None:
    """blocks: Text / Table / "PAGE" (forced page break). rotate: /Rotate of every page (text stays extractable)."""
    doc = fitz.open()
    cur = _Cursor(doc)
    cur.new_page()
    for b in blocks:
        if b == "PAGE":
            cur.new_page()
        elif isinstance(b, Table):
            _table(cur, b)
        else:
            _text(cur, b)
    n = len(doc)
    for i, page in enumerate(doc, 1):
        page.insert_text((PAGE_W - 110, PAGE_H - 30), f"Page {i} of {n}", fontname="helv", fontsize=8)
        if rotate:
            page.set_rotation(rotate)
    _save(doc, path)


def scan_pdf(src: Path, dst: Path, rotate: int = 0, dpi: int = 110) -> None:
    """Replace a born-digital PDF by an image-only copy (a 'scan'): no text layer, grey image per page."""
    born = fitz.open(src)
    doc = fitz.open()
    for p in born:
        pix = p.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_image(page.rect, stream=pix.tobytes("png"))
        if rotate:
            page.set_rotation(rotate)
    born.close()
    _save(doc, dst)


def _save(doc, path: Path) -> None:
    doc.set_metadata({"title": "_SYNTHETIC blind set v2", "author": "_SYNTHETIC", "creator": "make_blind_v2",
                      "producer": "make_blind_v2", "creationDate": FIXED_DATE, "modDate": FIXED_DATE})
    doc.subset_fonts()
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = doc.tobytes(garbage=4, deflate=True, no_new_id=True)
    doc.close()
    path.write_bytes(buf)


# ------------------------------------------------------------------ XLSX (stdlib only)
def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_xml(rows: list[list], merges: list[str], hidden_rows: set[int]) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for r, row in enumerate(rows, 1):
        hid = ' hidden="1"' if r in hidden_rows else ""
        cells = []
        for c, v in enumerate(row, 1):
            if v is None or v == "":
                continue
            ref = f"{_col(c)}{r}"
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>')
        out.append(f'<row r="{r}"{hid}>{"".join(cells)}</row>')
    out.append("</sheetData>")
    if merges:
        out.append(f'<mergeCells count="{len(merges)}">' + "".join(f'<mergeCell ref="{m}"/>' for m in merges) + "</mergeCells>")
    out.append("</worksheet>")
    return "".join(out)


def write_xlsx(path: Path, sheets: list[tuple[str, list[list], list[str], set[int]]]) -> None:
    """sheets: [(name, rows, merged ranges like 'A9:D9', 1-based hidden row numbers)]."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                  'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                  for i in range(1, len(sheets) + 1)) + "</Types>",
        "_rels/.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{pkg_rel}">'
        f'<Relationship Id="rId1" Type="{rel_ns}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}" xmlns:r="{rel_ns}"><sheets>'
        + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, *_r) in enumerate(sheets, 1))
        + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{pkg_rel}">'
        + "".join(f'<Relationship Id="rId{i}" Type="{rel_ns}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                  for i in range(1, len(sheets) + 1)) + "</Relationships>",
    }
    for i, (_n, rows, merges, hidden) in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = _sheet_xml(rows, merges, hidden)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 5, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, xml.encode("utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())


# ------------------------------------------------------------------ money formats
def indian(n: float) -> str:
    """4,12,35,000 grouping; paise only when not whole."""
    whole = round(n)
    s = str(abs(whole))
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    body = ",".join(groups + [tail])
    return ("-" if whole < 0 else "") + body


def western(n: float, decimals: int = 0) -> str:
    return f"{n:,.{decimals}f}"


def european(n: float) -> str:
    """410.000,00 (dot thousands, comma decimals)."""
    return f"{n:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
