"""W8: CSV/XLSX exports neutralise spreadsheet formulas (cells starting with = + - @ TAB CR)."""
from __future__ import annotations

import ast
import csv
import io
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security.spreadsheet import csv_text, neutralise_cell, safe_row

APP_DIR = Path(__file__).resolve().parents[1] / "app"
PAYLOADS = ["=HYPERLINK(\"http://evil.example\",\"x\")", "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "\r=1"]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_formula_text_is_quoted(payload: str) -> None:
    assert neutralise_cell(payload) == "'" + payload


@pytest.mark.parametrize("value", ["Vendor A", "", "a=b", 42, -3.5, None, True])
def test_other_values_are_unchanged(value: object) -> None:
    assert neutralise_cell(value) == value


def test_csv_text_neutralises_header_and_every_row() -> None:
    text = csv_text(["=bad", "ok"], [["=cmd|' /C calc'!A0", 1], ["fine", -2]])
    rows = list(csv.reader(io.StringIO(text)))
    assert rows == [["'=bad", "ok"], ["'=cmd|' /C calc'!A0", "1"], ["fine", "-2"]]
    assert safe_row(("+x", 0)) == ["'+x", 0]


def _functions_writing_csv() -> list[tuple[str, str, str]]:
    found = []
    for path in APP_DIR.rglob("*.py"):
        if "security" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                src = ast.get_source_segment(path.read_text(encoding="utf-8"), fn) or ""
                if "csv.writer(" in src or "DictWriter(" in src or "text/csv" in src:
                    found.append((str(path.relative_to(APP_DIR)), fn.name, src))
    return found


def test_every_csv_export_goes_through_the_neutraliser() -> None:
    exports = _functions_writing_csv()
    assert exports, "expected at least the admin analytics exports"
    raw = [f"{p}:{n}" for p, n, src in exports if "csv_text(" not in src and "safe_row(" not in src]
    assert not raw, f"CSV written without formula neutralisation: {raw}"


def test_admin_analytics_export_is_neutralised(auth_on: None, login: Callable[..., object]) -> None:
    with TestClient(app) as c:
        login(c, "boss@example.com")
        c.post("/api/v1/t", json={"events": [{"name": "=HYPERLINK(\"http://evil.example\")"}], "screen": "@x"},
               headers={"User-Agent": "=cmd|' /C calc'!A0"})
        raw = c.get("/api/v1/admin/analytics/export")
        view = c.get("/api/v1/admin/analytics/export-view?view=devices")
    assert raw.status_code == 200 and view.status_code == 200
    for r in (raw, view):
        for row in csv.reader(io.StringIO(r.text)):
            assert not any(cell.startswith(("=", "+", "-", "@", "\t", "\r")) for cell in row), row
