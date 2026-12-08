"""Hidden-text checks on a PDF page (Ask-04).

A span of text is hidden when a reader cannot see it but a parser still extracts it:
- render mode 3 (invisible) or zero opacity;
- placed outside the page / crop box;
- font size below MIN_FONT_PT;
- covered by an image or an opaque shape drawn after it;
- a colour close to the actual background under it (the last filled shape drawn beneath the text,
  white when there is none), not only white-on-white.

Every finding carries the page number and the span bbox so the PDF viewer can draw a red box.
Works on a pymupdf `Page`; `scan_document` runs it on every page. Nothing here calls a model.
"""
from __future__ import annotations

from bisect import bisect_right
from typing import Any

MIN_FONT_PT = 6.0
COLOUR_TOLERANCE = 0.1            # per channel, 0..1 (about 25 of 255)
COVER_FRACTION = 0.6              # an image / shape hides text when it covers this much of the span
OPAQUE = 0.9
OUTSIDE_FRACTION = 0.5            # less than half the span inside the crop box -> clipped

_WHITE = (1.0, 1.0, 1.0)


def _area(b: Any) -> float:
    return float(max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]))


def _overlap(a: Any, b: Any) -> float:
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return _area((x0, y0, x1, y1)) if x1 > x0 and y1 > y0 else 0.0


def _rgb(c: Any) -> tuple[float, float, float]:
    if c is None:
        return _WHITE
    if isinstance(c, (int, float)):
        return (float(c),) * 3
    c = tuple(float(x) for x in c)
    if len(c) == 1:
        return (c[0],) * 3
    if len(c) == 4:                                         # CMYK -> RGB
        k = c[3]
        return (1 - min(1.0, c[0] + k), 1 - min(1.0, c[1] + k), 1 - min(1.0, c[2] + k))
    return (c[0], c[1], c[2])


def _close(a: Any, b: Any) -> bool:
    return bool(max(abs(x - y) for x, y in zip(a, b, strict=False)) <= COLOUR_TOLERANCE)


def _span_text(span: dict[str, Any]) -> str:
    return "".join(chr(ch[0]) for ch in span.get("chars", ())).strip()


def _drawings_by_seq(page: Any) -> dict[int, dict[str, Any]]:
    # get_drawings(), not the faster raw get_cdrawings(): measured on a real submittal, the raw paths flag 6 visible
    # stamps as near-background text, so they are not equivalent here.
    out = {}
    for d in page.get_drawings():
        if d.get("seqno") is not None:
            out[d["seqno"]] = d
    return out


class _Drawings:
    """`_drawings_by_seq`, read on first use: `get_drawings()` is the slowest call on a page with many vector paths
    (a 108-page submittal spent ~45% of its scan there), and most pages never need a path's details."""

    def __init__(self, page: Any) -> None:
        self._page = page
        self._by_seq: dict[int, dict[str, Any]] | None = None

    def get(self, seq: int) -> dict[str, Any] | None:
        if self._by_seq is None:
            self._by_seq = _drawings_by_seq(self._page)
        return self._by_seq.get(seq)


class _Fills:
    """The bbox-log entries the checks use (`fill-image`, `fill-path`), in drawing order, with their log index."""

    def __init__(self, log: Any) -> None:
        self.entries = [(i, kind, tuple(rect)) for i, (kind, rect) in enumerate(log) if kind in ("fill-image", "fill-path")]
        self.seqs = [i for i, _, _ in self.entries]

    def after(self, seq: int) -> list[tuple[int, str, tuple[float, ...]]]:
        return self.entries[bisect_right(self.seqs, seq):]

    def before(self, seq: int) -> list[tuple[int, str, tuple[float, ...]]]:
        return self.entries[:bisect_right(self.seqs, seq - 1)]


def _background(seq: int, bbox: Any, fills: _Fills, drawings: Any) -> tuple[float, float, float]:
    """Fill colour of the last opaque filled shape drawn before `seq` under the span centre."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    for i, kind, rect in reversed(fills.before(seq)):
        if kind != "fill-path" or not (rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]):
            continue
        d = drawings.get(i)
        if d is None or d.get("fill") is None or (d.get("fill_opacity") or 1.0) < OPAQUE:
            continue
        if _painted_overlap(d, (cx - 0.5, cy - 0.5, cx + 0.5, cy + 0.5), rect) <= 0:
            continue                                        # the centre sits between the path's pieces (cell borders)
        return _rgb(d["fill"])
    return _WHITE


def _painted_overlap(d: dict[str, Any], bbox: Any, path_bbox: Any) -> float:
    """Area of `bbox` the path really paints. A path made only of rectangles / lines (table borders, cell rules) paints
    its pieces, not its bounding box; any curve keeps the bounding box (conservative)."""
    items = d.get("items") or []
    if not items or any(it[0] not in ("re", "l", "qu") for it in items):
        return _overlap(bbox, path_bbox)
    return sum(_overlap(bbox, tuple(it[1]) if it[0] == "re" else tuple(it[1].rect)) for it in items if it[0] != "l")


def _covered(seq: int, bbox: Any, fills: _Fills, drawings: Any) -> str | None:
    area = _area(bbox) or 1.0
    need = COVER_FRACTION * area
    for i, kind, rect in fills.after(seq):
        if rect[2] <= bbox[0] or rect[0] >= bbox[2] or rect[3] <= bbox[1] or rect[1] >= bbox[3]:
            continue                                        # cheap reject before the area maths
        if _overlap(bbox, rect) < need:
            continue
        if kind == "fill-image":
            return "covered_by_image"
        if kind == "fill-path":
            d = drawings.get(i)
            if d is not None and d.get("fill") is not None and (d.get("fill_opacity") or 1.0) >= OPAQUE \
                    and _painted_overlap(d, bbox, rect) / area >= COVER_FRACTION:
                return "covered_by_shape"
    return None


def _reason(span: dict[str, Any], page: Any, fills: _Fills, drawings: Any) -> str | None:
    bbox = tuple(span["bbox"])
    if span.get("type") == 3:
        return "render_mode_invisible"
    opacity = span.get("opacity")
    if (opacity if opacity is not None else 1.0) <= 0.05:
        return "zero_opacity"
    crop = tuple(page.cropbox)
    if _overlap(bbox, crop) < OUTSIDE_FRACTION * (_area(bbox) or 1.0):
        return "clipped_outside_page"
    if (span.get("size") or 0) < MIN_FONT_PT:
        return "tiny_font"
    seq = span.get("seqno", 0)
    covered = _covered(seq, bbox, fills, drawings)
    if covered:
        return covered
    if span.get("type") == 0 and _close(_rgb(span.get("color")), _background(seq, bbox, fills, drawings)):
        return "near_background_colour"
    return None


def find_hidden_text(page: Any, page_number: int) -> list[dict[str, Any]]:
    """Findings for one page: [{page, bbox, text, reason}]."""
    spans = [(span, text) for span in page.get_texttrace() if (text := _span_text(span))]
    if not spans:
        return []                                           # no text, nothing to hide: skip the costly drawing log
    fills = _Fills(page.get_bboxlog())
    drawings = _Drawings(page)
    out = []
    for span, text in spans:
        reason = _reason(span, page, fills, drawings)
        if reason:
            out.append({"page": page_number, "bbox": [round(v, 1) for v in span["bbox"]], "text": text, "reason": reason})
    return out


def scan_document(doc: Any) -> list[dict[str, Any]]:
    out = []
    for pno, page in enumerate(doc, start=1):
        out += find_hidden_text(page, pno)
    return out
