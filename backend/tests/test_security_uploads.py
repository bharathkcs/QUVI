"""W8 upload guards: PDF size/page caps, encrypted or broken PDFs refused with 422, parse time budget."""
from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.parsing import pdf as pdf_parsing
from app.security import pdf_limits


def _pdf(pages: int, password: str | None = None) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"Synthetic page {i + 1} _SYNTHETIC")
    if password:
        return bytes(doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password))
    return bytes(doc.tobytes())


def _write(tmp_path: Path, data: bytes) -> Path:
    p = tmp_path / "doc.pdf"
    p.write_bytes(data)
    return p


def test_page_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDF_MAX_PAGES", "2")
    with pytest.raises(pdf_limits.PdfRejected, match="3 pages; the limit is 2"):
        pdf_parsing.parse_pdf(_write(tmp_path, _pdf(3)))
    assert len(pdf_parsing.parse_pdf(_write(tmp_path, _pdf(2))).pages) == 2


def test_size_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_limits, "max_pdf_bytes", lambda: 100)
    with pytest.raises(pdf_limits.PdfRejected, match="larger than"):
        pdf_parsing.parse_pdf(_write(tmp_path, _pdf(1)))


def test_encrypted_pdf_is_refused(tmp_path: Path) -> None:
    with pytest.raises(pdf_limits.PdfRejected, match="password"):
        pdf_parsing.parse_pdf(_write(tmp_path, _pdf(1, password="s3cret")))


def test_broken_pdf_is_refused_not_crashed(tmp_path: Path) -> None:
    with pytest.raises(pdf_limits.PdfRejected, match="not a readable PDF"):
        pdf_parsing.parse_pdf(_write(tmp_path, b"%PDF-1.4\n garbage without objects"))


def test_parse_deadline_is_checked_between_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDF_PARSE_TIMEOUT_S", "0")
    with pytest.raises(pdf_limits.PdfRejected, match="took longer"):
        pdf_parsing.parse_pdf(_write(tmp_path, _pdf(2)))


def test_bounded_worker_gives_up_at_the_budget() -> None:
    t0 = time.monotonic()
    with pytest.raises(pdf_limits.PdfRejected, match="took longer"):
        pdf_limits.run_with_timeout(time.sleep, 3.0, timeout_s=0.0)
    assert time.monotonic() - t0 < 2.5
    assert pdf_limits.run_with_timeout(sum, [1, 2], timeout_s=5) == 3


@pytest.fixture
def project() -> Iterator[tuple[TestClient, str]]:
    with TestClient(app) as c:
        assert c.post("/api/v1/identify", json={"name": "Upload Tester", "email": "uploads.w8@example.com"}).status_code == 200
        pid = c.post("/api/v1/projects", json={"name": "W8 uploads"}).json()["id"]
        yield c, pid


def test_upload_with_too_many_pages_is_422(project: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch) -> None:
    c, pid = project
    monkeypatch.setenv("PDF_MAX_PAGES", "2")
    r = c.post(f"/api/v1/projects/{pid}/documents", data={"kind": "spec"}, files={"file": ("big.pdf", _pdf(3), "application/pdf")})
    assert r.status_code == 422 and "limit is 2" in r.text


def test_upload_of_a_locked_pdf_is_422(project: tuple[TestClient, str]) -> None:
    c, pid = project
    r = c.post(f"/api/v1/projects/{pid}/documents", data={"kind": "spec"},
               files={"file": ("locked.pdf", _pdf(1, password="pw"), "application/pdf")})
    assert r.status_code == 422 and "password" in r.text
