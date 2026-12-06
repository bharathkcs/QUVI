"""Spreadsheet formula-injection defence for every CSV/XLSX export (W8, OWASP "CSV Injection").

A text cell that starts with = + - @ TAB or CR is run as a formula by Excel/LibreOffice/Sheets (e.g.
`=HYPERLINK(...)` or DDE payloads planted in a vendor name or a user-agent string). Such text is prefixed with a
single quote, which spreadsheet apps show as plain text. Numbers stay numbers. The web UI's own CSV export
(web/components/table.tsx `csvCell`) applies the same rule in the browser."""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence

FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"


def neutralise_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(FORMULA_TRIGGERS):
        return "'" + value
    return value


def safe_row(row: Iterable[object]) -> list[object]:
    return [neutralise_cell(v) for v in row]


def csv_text(header: Sequence[object], rows: Iterable[Iterable[object]]) -> str:
    """The whole CSV document with every cell neutralised (header included: column names can be data too)."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(safe_row(header))
    w.writerows(safe_row(r) for r in rows)
    return buf.getvalue()
