"""PDF upload guards (W8): size cap, page-count cap, encrypted files refused, parse time budget.

- PDF_MAX_MB (default INTAKE_MAX_FILE_MB) and PDF_MAX_PAGES (default 500) are checked before any page is read;
- password-protected and unreadable files are refused with a clear message (422), never a 500;
- parsing has a time budget, PDF_PARSE_TIMEOUT_S (default 120, OCR included): the parser checks the deadline
  between pages, and uploads run it on a small bounded worker pool (PDF_PARSE_WORKERS, default 2) so the request
  returns 422 at the deadline even if one page is stuck. A stuck thread cannot be killed, so the pool is recycled
  at the deadline (the thread leaks until it returns, but later uploads are not starved).
- invalid env values (non-finite, negative, zero workers/pages/MB) are ignored with a warning."""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TypeVar

import pymupdf as fitz

from app.config import get_settings

MB = 1024 * 1024
DEFAULT_MAX_PAGES = 500
DEFAULT_TIMEOUT_S = 120.0
DEFAULT_WORKERS = 2
T = TypeVar("T")
log = logging.getLogger(__name__)
_pool_lock = threading.Lock()
_pool: ThreadPoolExecutor | None = None


class PdfRejected(ValueError):
    """The PDF is refused; the message is safe to show to the user."""


def _env_number(name: str, default: float, *, minimum: float = 0.0, allow_min: bool = False) -> float:
    """Read a numeric env knob; non-finite, non-numeric or out-of-range values fall back to `default` (logged)."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < minimum or (value == minimum and not allow_min):
        log.warning("ignoring invalid %s=%r; using default %s", name, raw, default)
        return default
    return value


def max_pdf_bytes() -> int:
    return int(_env_number("PDF_MAX_MB", get_settings().intake_max_file_mb) * MB)


def max_pdf_pages() -> int:
    return max(1, int(_env_number("PDF_MAX_PAGES", DEFAULT_MAX_PAGES)))


def parse_timeout_s() -> float:
    """Zero is allowed on purpose (zero budget: reject every parse); negative/nan/inf fall back to the default."""
    return _env_number("PDF_PARSE_TIMEOUT_S", DEFAULT_TIMEOUT_S, allow_min=True)


def parse_workers() -> int:
    return max(1, int(_env_number("PDF_PARSE_WORKERS", DEFAULT_WORKERS)))


def open_checked(data: bytes) -> fitz.Document:
    if len(data) > max_pdf_bytes():
        raise PdfRejected(f"PDF is larger than {max_pdf_bytes() // MB} MB")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except (fitz.FileDataError, RuntimeError, ValueError) as e:
        raise PdfRejected("the file is not a readable PDF") from e
    if doc.needs_pass:
        doc.close()
        raise PdfRejected("the PDF is password-protected; please upload an unlocked copy")
    if doc.page_count > max_pdf_pages():
        n = doc.page_count
        doc.close()
        raise PdfRejected(f"PDF has {n} pages; the limit is {max_pdf_pages()}")
    return doc


def deadline() -> float:
    return time.monotonic() + parse_timeout_s()


def check_deadline(until: float, page_no: int) -> None:
    if time.monotonic() >= until:
        raise PdfRejected(f"PDF took longer than {parse_timeout_s():.0f} s to read (stopped at page {page_no})")


def _executor() -> ThreadPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=parse_workers(), thread_name_prefix="pdf-parse")
        return _pool


def _recycle_pool(stuck: ThreadPoolExecutor) -> None:
    """A parse overran its deadline and cannot be killed: abandon its pool so stuck threads do not starve later uploads."""
    global _pool
    with _pool_lock:
        if _pool is stuck:
            _pool = None
    stuck.shutdown(wait=False, cancel_futures=True)
    log.warning("PDF parse exceeded its deadline; worker pool recycled (the stuck thread is abandoned)")


def run_with_timeout(fn: Callable[..., T], *args: object, timeout_s: float | None = None) -> T:
    """Run `fn(*args)` on the bounded parse pool and give up at the time budget (plus a small grace).

    A running thread cannot be cancelled, so on timeout the pool is recycled: later uploads get fresh workers."""
    budget = parse_timeout_s() if timeout_s is None else timeout_s
    pool = _executor()
    future = pool.submit(fn, *args)
    try:
        return future.result(timeout=budget + 1.0)
    except FutureTimeout as e:
        future.cancel()
        _recycle_pool(pool)
        raise PdfRejected(f"PDF took longer than {budget:.0f} s to read") from e
