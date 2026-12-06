"""OCR wiring (ADR 0009): engine choice, word spacing, number repair, and a typed result for a page nothing can read."""
import numpy as np
import pymupdf
import pytest

from app.parsing import ocr
from app.parsing.pdf import parse_pdf

needs_engine = pytest.mark.skipif(not ocr.available(), reason="no OCR engine installed")


def test_engine_off_reads_nothing(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "off")
    assert ocr.engine_name() == "none" and not ocr.available()
    doc = pymupdf.open()
    assert ocr.ocr_page(doc.new_page()) == []


def test_engine_auto_prefers_tesseract_then_rapidocr(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "auto")
    monkeypatch.setattr(ocr.shutil, "which", lambda _n: "/usr/bin/tesseract")
    assert ocr.engine_name() == "tesseract"
    monkeypatch.setattr(ocr.shutil, "which", lambda _n: None)
    monkeypatch.setattr(ocr, "_rapid_importable", lambda: True)
    assert ocr.engine_name() == "rapidocr"
    monkeypatch.setattr(ocr, "_rapid_importable", lambda: False)
    assert ocr.engine_name() == "none"


def test_join_words_repairs_numbers_not_columns():
    assert ocr.join_words(["Rated", "head:", "122.", "14", "m"], [1, .3, .3, .3, .3]) == "Rated head: 122.14 m"
    assert ocr.join_words(["Maximum", "efficiency:", "1", "17.4", "%"], [1, .3, .3, .3, .3]) == "Maximum efficiency: 117.4 %"
    assert ocr.join_words(["10", "20"], [1, 2.0]) == "10 20"                      # a wide gap is a column, not a number
    assert ocr.join_words(["Flow:", "213.05", "m/h"], [1, .3, .3]) == "Flow: 213.05 m\u00b3/h"
    assert ocr.join_words(["Ambient", "57.37", "\u2103"], [1, .3, .3]) == "Ambient 57.37 \u00b0C"
    assert ocr.join_words(["THD", "1.77.", "%"], [1, .3, .3]) == "THD 1.77 %"


def test_word_segments_split_on_wide_gaps():
    crop = np.full((20, 100, 3), 255, dtype=np.uint8)
    crop[:, 5:30] = 0
    crop[:, 60:90] = 0
    assert ocr.word_segments(crop) == [(5, 29), (60, 89)]
    assert ocr.word_segments(np.full((20, 50, 3), 255, dtype=np.uint8)) == []


@needs_engine
def test_scanned_page_is_read_with_spaces_and_confidence(tmp_path):
    src = pymupdf.open()
    page = src.new_page()
    page.insert_text((60, 100), "Net weight: 4,364 kg", fontsize=14)
    page.insert_text((60, 140), "Warranty: 30 months from commissioning", fontsize=14)
    pix = page.get_pixmap(dpi=200)
    scan = pymupdf.open()
    sp = scan.new_page(width=page.rect.width, height=page.rect.height)
    sp.insert_image(sp.rect, pixmap=pix)
    path = tmp_path / "scan.pdf"
    scan.save(path)
    doc = parse_pdf(path)
    texts = [ln.text for ln in doc.clean_lines()]
    assert doc.ocr_pages == [1]
    assert any("Net weight" in t and "4,364" in t for t in texts)
    assert any("30 months from commissioning" in t for t in texts)
    assert all(ln.source == "ocr" and ln.ocr_confidence and ln.ocr_confidence > 0.5 for ln in doc.clean_lines())
