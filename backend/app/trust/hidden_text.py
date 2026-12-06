"""Hidden-text checks on a PDF page (IMPROVEMENT_PLAN Ask-04).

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
    out = {}
    for d in page.get_drawings():
        if d.get("seqno") is not None:
            out[d["seqno"]] = d
    return out


def _background(seq: int, bbox: Any, log: Any, drawings: Any) -> tuple[float, float, float]:
    """Fill colour of the last opaque filled shape drawn before `seq` under the span centre."""
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    for i in range(min(seq, len(log)) - 1, -1, -1):
        kind, rect = log[i]
        if kind != "fill-path" or not (rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]):
            continue
        d = drawings.get(i)
        if d is None or d.get("fill") is None or (d.get("fill_opacity") or 1.0) < OPAQUE:
            continue
        return _rgb(d["fill"])
    return _WHITE


def _covered(seq: int, bbox: Any, log: Any, drawings: Any) -> str | None:
    area = _area(bbox) or 1.0
    for i in range(seq + 1, len(log)):
        kind, rect = log[i]
        if _overlap(bbox, rect) / area < COVER_FRACTION:
            continue
        if kind == "fill-image":
            return "covered_by_image"
        if kind == "fill-path":
            d = drawings.get(i)
            if d is not None and d.get("fill") is not None and (d.get("fill_opacity") or 1.0) >= OPAQUE:
                return "covered_by_shape"
    return None


def _reason(span: dict[str, Any], page: Any, log: Any, drawings: Any) -> str | None:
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
    covered = _covered(seq, bbox, log, drawings)
    if covered:
        return covered
    if span.get("type") == 0 and _close(_rgb(span.get("color")), _background(seq, bbox, log, drawings)):
        return "near_background_colour"
    return None


def find_hidden_text(page: Any, page_number: int) -> list[dict[str, Any]]:
    """Findings for one page: [{page, bbox, text, reason}]."""
    log = page.get_bboxlog()
    drawings = _drawings_by_seq(page)
    out = []
    for span in page.get_texttrace():
        text = _span_text(span)
        if not text:
            continue
        reason = _reason(span, page, log, drawings)
        if reason:
            out.append({"page": page_number, "bbox": [round(v, 1) for v in span["bbox"]], "text": text, "reason": reason})
    return out


def scan_document(doc: Any) -> list[dict[str, Any]]:
    out = []
    for pno, page in enumerate(doc, start=1):
        out += find_hidden_text(page, pno)
    return out
