# ADR-0009: OCR for scanned pages (RapidOCR fallback, typed unreadable pages)

Status: accepted.

## Context
A scanned page has no text layer. The parser called the Tesseract command line only, which is not installed on most
machines, so every scanned bid and submittal was skipped (10 of 148 packages on the generation-3 set) and an agent could
neither read nor honestly say it could not.

## Decision
- `app/parsing/ocr.py` picks the engine: `OCR_ENGINE=auto` (default) uses Tesseract when it is on the PATH, else RapidOCR
  (PP-OCR on `onnxruntime`, already a runtime dependency; the models ship inside the `rapidocr-onnxruntime` wheel, so
  nothing is downloaded and nothing calls a network). `off` disables OCR.
- RapidOCR is an optional extra (`pip install .[ocr]`), not a base dependency: the wheel is small but only scanned
  documents need it. Without any engine a scanned page is reported, not guessed.
- The recogniser drops spaces on long lines, which breaks every label rule. Each detected line is cut at ink-free gaps wider
  than 0.22 of the line height and each word is recognised on its own; a gap up to 0.40 inside a number is joined
  ('1 17.4' is 117.4). Pages are read at 150 dpi (about 5 s per A4 page with 4 threads on a shared laptop).
- OCR confidence is kept per line (`Line.ocr_confidence`) and shown by Bid leveling when a total was read at low confidence.
- `ParsedDocument.unreadable_pages` and `unreadable_report()` give every agent that reads documents (Vendor trust, Bid
  leveling, Submittal check, Alternatives) the same typed answer: `unreadable_pages: [{document, page, reason}]` plus a
  warning "Could not read page N of FILE". Nothing on such a page is used.

## Consequences
Scanned bids and submittals are scored instead of skipped. OCR can still misread a digit; the existing verification of a
quote against its page, the low-confidence warning and the arithmetic cross-check on totals stay on. Superscripts are
lost at 150 dpi: "m/h" after a number is read as m3/h (metres per hour is not a datasheet unit).
Covered by `tests/test_ocr.py` and `tests/test_workstream_a_fixes.py`.
