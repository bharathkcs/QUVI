"""Writes sample_docs/xlsx/bid_vendor_D_synthetic.xlsx (stdlib only; _SYNTHETIC data, no real vendor)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parents[1] / "sample_docs" / "xlsx" / "bid_vendor_D_synthetic.xlsx"
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
ROWS: list[tuple[str, str | float]] = [
    ("Bidder", "Vendor D Switchgear Pvt Ltd (synthetic)"),
    ("Package", "SWG-01"),
    ("Total price (INR)", 41500000),
    ("Delivery weeks", 30),
    ("Offer validity (days)", 90),
    ("Freight", "Included"),
    ("Factory acceptance test", "Included"),
    ("Spares", "Excluded"),
    ("Warranty", "24 months"),
]


def _cell(ref: str, v: str | float) -> str:
    if isinstance(v, str):
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
    return f'<c r="{ref}"><v>{v}</v></c>'


def build() -> bytes:
    rows = "".join(f'<row r="{i}">{_cell(f"A{i}", a)}{_cell(f"B{i}", b)}</row>' for i, (a, b) in enumerate(ROWS, 1))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        z.writestr(
            "xl/workbook.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><workbook {NS} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Bid" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"'
            ' Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0" encoding="UTF-8"?><worksheet {NS}><sheetData>{rows}</sheetData></worksheet>')
    return b.getvalue()


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(build())
    print(f"wrote {OUT}")
