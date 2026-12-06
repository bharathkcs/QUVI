"""A1-02: content hash of a bid's attachments, so an identical re-sent attachment links to the existing Bid version
instead of creating a new one. sha256 of the normalised bytes: line endings unified, trailing whitespace dropped, and
in PDFs the per-save metadata (/CreationDate, /ModDate, /ID) removed; the file order does not matter."""
from __future__ import annotations

import hashlib
import re

_PDF_VOLATILE = re.compile(rb"/(CreationDate|ModDate)\s*\([^)]{0,64}\)|/ID\s*\[\s*<[0-9A-Fa-f]{0,128}>\s*<[0-9A-Fa-f]{0,128}>\s*\]")
_TRAILING_WS = re.compile(rb"[ \t]+\n")


def normalise(data: bytes, name: str = "") -> bytes:
    if data[:5] == b"%PDF-":
        data = _PDF_VOLATILE.sub(b"", data)
    if data[:4] == b"PK\x03\x04":                          # zip-based (xlsx/docx/zip): bytes as they are
        return data
    data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return _TRAILING_WS.sub(b"\n", data).rstrip()


def content_hash(files: list[tuple[str, bytes]]) -> str:
    """One hash for a set of attachments (order-independent)."""
    parts = sorted(hashlib.sha256(normalise(d, n)).hexdigest() for n, d in files)
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()
