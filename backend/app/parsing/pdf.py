"""PDF parsing with page / line / bbox for citations (spec section 6.2).

PyMuPDF gives text with coordinates and span styling, which lets us find
invisible or tiny text. Docling/OCR are later-phase additions behind the
same `ParsedDocument` shape.
"""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path


from app.security import pdf_limits

if TYPE_CHECKING:
    import pymupdf
from app.security.pdf_limits import PdfRejected  # noqa: F401  re-exported for callers
from app.trust.injection import TINY_FONT_PT, color_is_invisible, looks_like_injection

_BOILERPLATE = re.compile(r"^(synthetic demo document\b.*|page \d+ of \d+)$", re.I)

log = logging.getLogger("parsing")

_ODD_SPACES = re.compile("[\u00a0\u2000-\u200a\u202f\u205f\u3000]")
_SOFT_HYPHEN = "\u00ad"
_UNREADABLE_GLYPH = "\ufffd"


def _plain_spaces(text: str) -> str:
    """No-break / typographic spaces read as plain spaces and soft hyphens vanish, so labels and clause wording still match."""
    return _ODD_SPACES.sub(" ", text).replace(_SOFT_HYPHEN, "")


@dataclass
class Line:
    page: int
    n: int                      # 1-based line number within the page
    text: str
    bbox: tuple[float, float, float, float]
    suspicious: str | None = None   # reason, when flagged
    n_end: int | None = None        # last line when two physical lines were joined
    source: str = "text"            # "text" | "ocr" (X-01 / A3-09): where the characters came from
    ocr_confidence: float | None = None   # mean OCR word confidence 0..1; None for born-digital text
    quote: str | None = None        # the text as printed on the page when `text` was rebuilt from several cells


@dataclass
class Page:
    number: int
    lines: list[Line]
    ocr: bool = False
    vision: bool = False        # text came from the LLM_VISION fallback (parsing.vision_page)
    garbled: bool = False       # the text layer is mostly shifted / CID glyphs (parsing.garble); OCR'd when `ocr` is set

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines)

    @property
    def clean_text(self) -> str:
        return "\n".join(l.text for l in self.lines if not l.suspicious)

    @property
    def ocr_confidence(self) -> float | None:
        """Lowest OCR line confidence on the page (A3-09); None when no line came from OCR."""
        vals = [l.ocr_confidence for l in self.lines if l.ocr_confidence is not None]
        return min(vals) if vals else None


@dataclass
class ParsedDocument:
    filename: str
    sha256: str
    pages: list[Page]
    suspicious: list[dict[str, Any]] = field(default_factory=list)
    vendor_hint: str | None = None          # the supplier name the buyer typed when adding the bid by hand

    @property
    def ocr_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.ocr]

    @property
    def garbled_pages(self) -> list[int]:
        """Pages whose text layer is not the printed text (broken font map), whether or not OCR then read them."""
        return [p.number for p in self.pages if p.garbled]

    @property
    def unreadable_pages(self) -> list[int]:
        """Pages no agent can read: under MIN_READABLE_CHARS of text (blank, image-only with no OCR engine, failed OCR) or mostly
        replacement glyphs. An agent says 'could not read page N' for these instead of guessing or crashing."""
        out = []
        for p in self.pages:
            text = " ".join(l.text for l in p.lines if not l.suspicious)
            garbled = text.count(_UNREADABLE_GLYPH) > GARBLED_SHARE * max(len(text), 1)
            if len(text.strip()) < MIN_READABLE_CHARS or garbled or (p.garbled and not p.ocr):
                out.append(p.number)
        return out

    def clean_lines(self, drop_boilerplate: bool = True) -> list[Line]:
        out: list[Line] = []
        for p in self.pages:
            for l in p.lines:
                if l.suspicious:
                    continue
                if drop_boilerplate and _BOILERPLATE.match(l.text.strip()):
                    continue
                out.append(l)
        return out

    def logical_lines(self) -> list[Line]:
        """Clean lines, with a line that ends in ':' joined to the next one
        (wrapped price lines such as 'Lump sum price ...:' + 'INR 4,00,00,000')."""
        lines = self.clean_lines()
        out: list[Line] = []
        i = 0
        while i < len(lines):
            cur = lines[i]
            if cur.text.rstrip().endswith(":") and i + 1 < len(lines) and lines[i + 1].page == cur.page:
                nxt = lines[i + 1]
                bb = (min(cur.bbox[0], nxt.bbox[0]), cur.bbox[1], max(cur.bbox[2], nxt.bbox[2]), nxt.bbox[3])
                confs = [c for c in (cur.ocr_confidence, nxt.ocr_confidence) if c is not None]
                src = "ocr" if "ocr" in (cur.source, nxt.source) else cur.source
                out.append(Line(cur.page, cur.n, f"{cur.text.rstrip()} {nxt.text.strip()}", bb, n_end=nxt.n,
                                source=src, ocr_confidence=min(confs) if confs else None))
                i += 2
            else:
                out.append(cur)
                i += 1
        return out


OCR_DPI = 300
MIN_READABLE_CHARS = 8        # a page with less text than this after OCR is reported as unreadable
GARBLED_SHARE = 0.2
MIN_TEXT_CHARS = 20          # a page with less text than this and an image is treated as scanned


def ocr_page(page: pymupdf.Page) -> list[tuple[str, tuple[Any, ...], float]]:
    """OCR of one page (Tesseract, else RapidOCR; see app.parsing.ocr) -> [(text, bbox in PDF points, confidence 0-100)]."""
    from app.parsing import ocr
    return list(ocr.ocr_page(page))


def _min_chars_after_ocr() -> int:
    from app.config import get_settings
    return get_settings().ocr_min_text_chars_per_page


def _vision_lines(page: pymupdf.Page, pno: int, filename: str) -> list[Line]:
    """LLM_VISION transcription of a scanned page (spec 10.2); [] when disabled or unavailable. The model returns
    no coordinates, so each line gets an equal horizontal band of the page; lines are screened for injection."""
    from app.parsing import vision
    if not vision.enabled():
        return []
    texts, _res = vision.vision_page(page.get_pixmap(dpi=OCR_DPI).tobytes("png"), pno, filename)
    if not texts:
        return []
    r = page.rect
    h = (r.y1 - r.y0) / len(texts)
    return [Line(pno, 0, t, (round(r.x0, 1), round(r.y0 + i * h, 1), round(r.x1, 1), round(r.y0 + (i + 1) * h, 1)),
                 "addressed_to_ai_reviewer" if looks_like_injection(t) else None, source="ocr")
            for i, t in enumerate(texts)]


def _mark_hidden(page: pymupdf.Page, pno: int, lines: list[Line]) -> None:
    """Flag lines that overlap a hidden-text finding (app.trust.hidden_text). A line keeps an earlier reason."""
    from app.trust.hidden_text import find_hidden_text
    try:
        hits = find_hidden_text(page, pno)
    except (RuntimeError, ValueError, KeyError, IndexError) as e:      # a malformed page must not stop parsing
        log.warning("hidden-text scan failed on page %s: %s", pno, e)
        return
    for hit in hits:
        hb = hit["bbox"]
        harea = max(0.0, hb[2] - hb[0]) * max(0.0, hb[3] - hb[1]) or 1.0
        for ln in lines:
            if ln.suspicious:
                continue
            lb = ln.bbox
            w, h = min(lb[2], hb[2]) - max(lb[0], hb[0]), min(lb[3], hb[3]) - max(lb[1], hb[1])
            if w > 0 and h > 0 and w * h >= 0.5 * harea:
                ln.suspicious = hit["reason"]


GARBLED_REASON = "garbled_text"


def _garbled_fallback(page: pymupdf.Page, lines: list[Line], is_ocr: bool) -> tuple[bool, bool]:
    """Mark shifted / CID lines so no agent reads them (TRACK03 Step 4). A page that is mostly such lines is OCR'd when an
    engine is available; otherwise it is reported as garbled (unreadable). Returns (is_ocr, is_garbled); edits `lines`."""
    from app.parsing import garble, ocr
    if is_ocr:
        return True, False                                  # already OCR'd: the text layer was not used
    for l in lines:
        if not l.suspicious and garble.is_garbled(l.text):
            l.suspicious = GARBLED_REASON
    if garble.garbled_share([l.text for l in lines]) < garble.GARBLED_PAGE_SHARE:
        return False, False
    if not ocr.available():
        return False, True
    read = [(t, bb, c) for t, bb, c in ocr_page(page) if t.strip()]
    if not read:
        return False, True
    kept = [l for l in lines if l.suspicious and l.suspicious != GARBLED_REASON]
    lines[:] = kept + [Line(page.number + 1, 0, t, tuple(round(v, 1) for v in bb),
                            "addressed_to_ai_reviewer" if looks_like_injection(t) else None, source="ocr",
                            ocr_confidence=round(min(max(float(c), 0.0), 100.0) / 100.0, 3)) for t, bb, c in read]
    return True, True


def parse_pdf(path: str | Path) -> ParsedDocument:
    path = Path(path)
    data = path.read_bytes()
    doc = pdf_limits.open_checked(data)                 # W8: size / page-count caps, locked or broken files -> PdfRejected
    until = pdf_limits.deadline()
    pages: list[Page] = []
    flagged: list[dict[str, Any]] = []
    for pno, page in enumerate(doc.pages(), start=1):
        pdf_limits.check_deadline(until, pno)
        raw = page.get_text("dict")
        lines: list[Line] = []
        for block in raw["blocks"]:
            for ln in block.get("lines", []):
                spans = [s for s in ln["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = _plain_spaces(" ".join(s["text"].strip() for s in spans))
                reason = None
                if any(s["size"] < TINY_FONT_PT for s in spans):
                    reason = "tiny_text"
                elif all(color_is_invisible(s["color"]) for s in spans):
                    reason = "invisible_text"
                elif looks_like_injection(text):
                    reason = "addressed_to_ai_reviewer"
                lines.append(Line(pno, 0, text, tuple(round(v, 1) for v in ln["bbox"]), reason))
        _mark_hidden(page, pno, lines)                   # Ask-04: background colour, render mode 3, clipped, covered text
        is_ocr = False
        if sum(len(l.text) for l in lines) < MIN_TEXT_CHARS and page.get_images():
            for text, bb, conf in ocr_page(page):            # scanned page: OCR fallback (spec 10.2)
                reason = "addressed_to_ai_reviewer" if looks_like_injection(text) else None
                conf = round(min(max(float(conf), 0.0), 100.0) / 100.0, 3)     # A3-09: kept for the verifier
                lines.append(Line(pno, 0, text, tuple(round(v, 1) for v in bb), reason, source="ocr", ocr_confidence=conf))
            is_ocr = True
        is_ocr, is_garbled = _garbled_fallback(page, lines, is_ocr)
        is_vision = False
        if is_ocr and sum(len(l.text) for l in lines) < _min_chars_after_ocr():
            vlines = _vision_lines(page, pno, path.name)             # still too little text: vision fallback
            if vlines:
                lines = [l for l in lines if l.suspicious] + vlines
                is_vision = True
        lines.sort(key=lambda l: (round(l.bbox[1]), l.bbox[0]))
        for i, l in enumerate(lines, start=1):
            l.n = i
            if l.suspicious and l.suspicious != GARBLED_REASON:       # unreadable glyphs are not hidden text
                flagged.append({"document": path.name, "page": pno, "line": i, "text": l.text,
                                "reason": l.suspicious, "action": "flag_and_ignore",
                                "bbox": [round(float(v), 1) for v in l.bbox] if l.bbox else None})
        pages.append(Page(pno, lines, ocr=is_ocr, vision=is_vision, garbled=is_garbled))
    return ParsedDocument(path.name, hashlib.sha256(data).hexdigest(), pages, flagged)


def unreadable_report(docs: list[ParsedDocument | None]) -> tuple[list[dict[str, Any]], list[str]]:
    """([{document, page, reason}], one 'could not read page N of FILE' warning per document) for the pages nothing could read."""
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    for d in docs:
        if d is None or not d.unreadable_pages:
            continue
        pages = d.unreadable_pages
        reason = "scanned page and no OCR engine is available" if _scan_only(d, pages) else "no readable text found"
        rows += [{"document": d.filename, "page": n, "reason": reason} for n in pages]
        notes.append(f"Could not read page{'s' if len(pages) > 1 else ''} {', '.join(map(str, pages))} of {d.filename} ({reason}); "
                     "nothing on that page was used.")
    return rows, notes


def _scan_only(doc: ParsedDocument, pages: list[int]) -> bool:
    return any(p.ocr and p.number in pages for p in doc.pages)


def note_unreadable(docs: list[ParsedDocument | None], warnings: list[str]) -> list[dict[str, Any]]:
    """`unreadable_report`, adding the warnings to `warnings` and returning the rows."""
    rows, notes = unreadable_report(docs)
    warnings.extend(notes)
    return rows

