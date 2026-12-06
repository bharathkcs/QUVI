"""OCR for scanned pages: Tesseract when installed, else RapidOCR (onnxruntime), else nothing (ADR 0009).

Every engine returns the same shape, [(line text, bbox in PDF points, mean word confidence 0-100)], so the PDF parser does not
care which one ran. Choose with OCR_ENGINE=auto|tesseract|rapidocr|off. A page that no engine can read returns [] and the
parser reports it as unreadable (typed, never guessed). Nothing here touches the network; models ship inside the wheel.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import pymupdf

OCR_DPI = 300
RAPID_DPI = 150                 # RapidOCR is read at 150 dpi: same accuracy on 10-pt print, a quarter of the time
RAPID_THREADS = 4
TESSERACT_TIMEOUT_S = 120
WORD_GAP_EM = 0.22              # an ink-free gap this fraction of the line height splits two words
WORD_PAD_PX = 3
NUMBER_GAP_EM = 0.40            # a gap up to this inside a number ('1 17.4', '1 .77') is recogniser noise: join the pieces

_STRAY_DOT = re.compile(r"(?<=\d)\.(?=\s*%)")

_CUBIC_PER_HOUR = re.compile(r"(\d\s*)m/h\b")     # the superscript is lost at 150 dpi; metres per hour is no datasheet unit

OcrLine = tuple[str, tuple[float, float, float, float], float]

_engine_lock = threading.Lock()
_rapid: Any = None



def engine_name() -> str:
    """The engine OCR would use now: 'tesseract', 'rapidocr' or 'none'."""
    want = os.getenv("OCR_ENGINE", "auto").lower()
    if want == "off":
        return "none"
    if want in ("auto", "tesseract") and shutil.which("tesseract"):
        return "tesseract"
    if want in ("auto", "rapidocr") and _rapid_importable():
        return "rapidocr"
    return "none"


def available() -> bool:
    return engine_name() != "none"


def _rapid_importable() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def ocr_page(page: pymupdf.Page) -> list[OcrLine]:
    name = engine_name()
    if name == "tesseract":
        return _tesseract(page)
    if name == "rapidocr":
        return _rapidocr(page)
    return []


def _tesseract(page: pymupdf.Page) -> list[OcrLine]:
    pix = page.get_pixmap(dpi=OCR_DPI)
    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "p.png"
        pix.save(img)
        out = subprocess.run(["tesseract", str(img), "stdout", "--psm", "4", "-l", os.getenv("OCR_LANGS", "eng"), "tsv"],
                             capture_output=True, text=True, timeout=TESSERACT_TIMEOUT_S, check=False).stdout
    k = 72.0 / OCR_DPI
    groups: dict[tuple[int, int, int], list[tuple[int, int, int, int, float, str]]] = {}
    for row in out.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        groups.setdefault((int(f[2]), int(f[3]), int(f[4])), []).append(
            (int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10]), f[11]))
    lines: list[OcrLine] = []
    for ws in groups.values():
        x0, y0 = min(w[0] for w in ws), min(w[1] for w in ws)
        x1, y1 = max(w[0] + w[2] for w in ws), max(w[1] + w[3] for w in ws)
        lines.append((" ".join(w[5] for w in ws), (x0 * k, y0 * k, x1 * k, y1 * k), sum(w[4] for w in ws) / len(ws)))
    return lines


def _get_rapid() -> Any:
    global _rapid
    with _engine_lock:
        if _rapid is None:
            from rapidocr_onnxruntime import RapidOCR
            _rapid = RapidOCR(intra_op_num_threads=RAPID_THREADS, inter_op_num_threads=1)
        return _rapid


def join_words(words: list[str], gaps_em: list[float]) -> str:
    """Words back into a line. A narrow gap between two pieces of one number is noise, not a space."""
    out: list[str] = []
    for w, gap in zip(words, gaps_em, strict=True):
        glued = bool(out) and gap <= NUMBER_GAP_EM and (
            (out[-1][-1:].isdigit() and (w[:1].isdigit() or (w[:1] == "." and w[1:2].isdigit())))
            or (out[-1][-2:-1].isdigit() and out[-1][-1:] == "." and w[:1].isdigit()))
        if glued:
            out[-1] += w
        else:
            out.append(w)
    return _CUBIC_PER_HOUR.sub(r"\1m³/h", _STRAY_DOT.sub("", " ".join(out))).replace("℃", "°C")


def word_segments(crop: Any) -> list[tuple[int, int]]:
    """Column ranges of the words in a text-line crop: a run of ink-free columns wider than WORD_GAP_EM of the line height
    separates two words. The recogniser drops spaces on long lines, so each word is recognised on its own."""
    import numpy as np
    gray = crop.mean(axis=2) if crop.ndim == 3 else crop
    ink = (gray < max(gray.min() + 0.45 * (gray.max() - gray.min()), 1.0)).any(axis=0)
    cols = np.flatnonzero(ink)
    if cols.size == 0:
        return []
    gap = max(2, int(WORD_GAP_EM * crop.shape[0]))
    cuts = np.flatnonzero(np.diff(cols) > gap)
    starts = [int(cols[0])] + [int(cols[i + 1]) for i in cuts]
    ends = [int(cols[i]) for i in cuts] + [int(cols[-1])]
    return list(zip(starts, ends, strict=True))


def _line_crops(eng: Any, img: Any) -> tuple[list[Any], list[Any], list[Any]]:
    """(boxes, line crops, orientation labels) of one page image. The labels only vote on turning the whole page: the
    per-line classifier is wrong often enough on upright lines that its crops are not used."""
    import numpy as np
    boxes, _ = eng(img, use_rec=False)
    if not boxes:
        return [], [], []
    arr = [np.array(b, dtype=np.float32) for b in boxes]
    crops = eng.get_crop_img_list(img, arr)
    _, labels, _ = eng.text_cls(list(crops))
    return arr, crops, [lab[0] for lab in labels]


def _rapidocr(page: pymupdf.Page) -> list[OcrLine]:
    import numpy as np
    eng = _get_rapid()
    pix = page.get_pixmap(dpi=RAPID_DPI, colorspace=pymupdf.csRGB)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3)
    arr, crops, labels = _line_crops(eng, img)
    flipped = bool(labels) and sum(lab == "180" for lab in labels) > len(labels) / 2
    if flipped:                                              # a page scanned upside down: turn the whole page, then read it
        img = np.ascontiguousarray(img[::-1, ::-1])
        arr, crops, labels = _line_crops(eng, img)
    if not crops:
        return []
    pieces: list[Any] = []
    owner: list[int] = []
    gap_em: list[float] = []
    for i, crop in enumerate(crops):
        segs = word_segments(crop)
        prev_end: int | None = None
        for x0, x1 in segs if len(segs) > 1 else [(0, crop.shape[1] - 1)]:
            pieces.append(crop[:, max(0, x0 - WORD_PAD_PX): x1 + 1 + WORD_PAD_PX])
            owner.append(i)
            gap_em.append(1.0 if prev_end is None else (x0 - prev_end) / max(crop.shape[0], 1))
            prev_end = x1
    recs, _ = eng.text_rec(pieces)
    words: dict[int, list[tuple[str, float, float]]] = {}
    for i, rec, g in zip(owner, recs, gap_em, strict=True):
        words.setdefault(i, []).append((str(rec[0]).strip(), float(rec[1]), g))
    k = 72.0 / RAPID_DPI
    lines: list[OcrLine] = []
    for i, box in enumerate(arr):
        ws = [w for w in words.get(i, []) if w[0]]
        if not ws:
            continue
        xs, ys = box[:, 0], box[:, 1]
        if flipped:                                          # report positions on the page as printed, not as turned
            xs, ys = pix.w - xs, pix.h - ys
        bbox = (float(xs.min()) * k, float(ys.min()) * k, float(xs.max()) * k, float(ys.max()) * k)
        lines.append((join_words([w[0] for w in ws], [w[2] for w in ws]), bbox, 100.0 * sum(w[1] for w in ws) / len(ws)))
    return lines
