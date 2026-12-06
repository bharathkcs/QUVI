"""The bid-link form PDF: a vendor's portal answers rendered in the wording the leveling rules read."""
from __future__ import annotations

from typing import Any

from app.models import Package


def _indian(x: float) -> str:
    """Rounded amount with Indian digit grouping (12,34,567)."""
    s = f"{int(round(x))}"
    head, tail = s[:-3], s[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts + [tail]) if (head or parts) else tail


def _render(lines: list[str]) -> bytes:
    """One line per row on A4; long BOQs continue on the next page."""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 11)
    y = 800
    for ln in lines:
        if y < 50:
            c.showPage()
            c.setFont("Helvetica", 11)
            y = 800
        c.drawString(60, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


def form_pdf(
    vendor: str,
    pkg: Package,
    legal_name: str,
    total: float,
    currency: str,
    weeks: float,
    validity: int,
    scope: dict[str, Any],
    boq: list[dict[str, Any]] | None = None,
) -> bytes:
    """Render the vendor's bid-link form as a PDF whose wording the leveling rules read (and citations point to)."""
    from app.config import load_yaml

    desc = {l["code"]: l["description"] for l in load_yaml("scope_templates.yaml").get(pkg.category, {}).get("scope_lines", [])}

    indian = _indian
    lines = [
        f"Quotation - {vendor}",
        f"Submitted through the bid link for {pkg.rfq_ref} by {legal_name}.",
        f"Total price: {currency if currency != 'INR' else 'INR'} {indian(total)}",
        f"Delivery {weeks:g} weeks from receipt of approved drawings.",
        f"Price valid for {validity} days from date of quotation.",
    ]
    for code, v in scope.items():
        name = desc.get(code, code.replace("_", " "))
        if v["treatment"] == "included":
            lines.append(f"{name} is included.")
        elif v["treatment"] == "excluded":
            lines.append(f"{name} is not included.")
        else:
            lines.append(f"{name} will be charged separately at Rs {indian(v['amount'])}.")
    for b in boq or []:  # A1-05: priced BOQ lines in the wording parse_boq_line reads
        if b.get("qty") and b.get("unit"):
            amount = indian(b["price"] * b["qty"])
            lines.append(f"Item {b['item_no']}: {b['item']}, {b['qty']:g} {b['unit']} @ INR {indian(b['price'])} = INR {amount}")
    return _render(lines)


