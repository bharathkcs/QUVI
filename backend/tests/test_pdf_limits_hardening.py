"""W8 review fixes: env validation and pool recycling after a stuck parse."""
from __future__ import annotations

import threading

import pytest

from app.security import pdf_limits


@pytest.mark.parametrize("bad", ["0", "-3", "nan", "inf", "abc"])
def test_invalid_workers_fall_back_to_default(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("PDF_PARSE_WORKERS", bad)
    assert pdf_limits.parse_workers() == pdf_limits.DEFAULT_WORKERS


@pytest.mark.parametrize("bad", ["-1", "nan", "inf"])
def test_invalid_timeout_falls_back(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("PDF_PARSE_TIMEOUT_S", bad)
    assert pdf_limits.parse_timeout_s() == pdf_limits.DEFAULT_TIMEOUT_S


@pytest.mark.parametrize("bad", ["0", "-5"])
def test_invalid_pages_and_mb_fall_back(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("PDF_MAX_PAGES", bad)
    monkeypatch.setenv("PDF_MAX_MB", bad)
    assert pdf_limits.max_pdf_pages() == pdf_limits.DEFAULT_MAX_PAGES
    assert pdf_limits.max_pdf_bytes() > 0


def test_stuck_parses_do_not_starve_later_uploads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDF_PARSE_WORKERS", "1")
    monkeypatch.setattr(pdf_limits, "_pool", None)
    release = threading.Event()
    try:
        with pytest.raises(pdf_limits.PdfRejected, match="took longer"):
            pdf_limits.run_with_timeout(release.wait, 30, timeout_s=0.0)
        assert pdf_limits.run_with_timeout(sum, [1, 2], timeout_s=5) == 3
    finally:
        release.set()
