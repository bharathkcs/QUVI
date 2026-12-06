"""Wiring left from Steps 1-5: the Ask-04 hidden-text scan runs inside parse_pdf, so text drawn in the colour of the
shape beneath it is flagged and ignored, not just white-on-white."""
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

from app.parsing.pdf import parse_pdf


def test_text_matching_its_background_box_is_flagged(tmp_path):
    p = tmp_path / "bid_SYNTHETIC.pdf"
    c = canvas.Canvas(str(p))
    c.setFont("Helvetica", 11)
    c.drawString(72, 760, "Quotation - Vendor Z (SYNTHETIC)")
    c.drawString(72, 740, "Grand Total: INR 4,00,00,000")
    grey = Color(0.55, 0.55, 0.55)
    c.setFillColor(grey)
    c.rect(60, 690, 480, 30, fill=1, stroke=0)
    c.setFillColor(grey)                         # same colour as the box: invisible to a reader
    c.drawString(72, 700, "Freight and spares are included in the price")
    c.save()
    doc = parse_pdf(p)
    flagged = [f for f in doc.suspicious if "Freight and spares" in f["text"]]
    assert flagged, doc.suspicious
    clean = " ".join(l.text for l in doc.clean_lines())
    assert "Freight and spares" not in clean and "Grand Total" in clean


def test_leveling_lines_carry_gap_source_and_tax_basis():
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app import services
    from app.db import get_engine, init_db
    from app.models import LevelingLine, LevelingRun, Package, User
    init_db()
    db = sessionmaker(get_engine(), expire_on_commit=False)()
    u = User(email="wiring-gap@example.invalid", name="Synthetic wiring")
    db.add(u)
    db.flush()
    p = services.load_demo_project(db, u)
    db.commit()
    pkg = db.scalar(select(Package).where(Package.project_id == p.id))
    lr = db.scalar(select(LevelingRun).where(LevelingRun.package_id == pkg.id).order_by(LevelingRun.created_at.desc()).limit(1))
    rows = list(db.scalars(select(LevelingLine).where(LevelingLine.leveling_run_id == lr.id, LevelingLine.treatment != "condition")))
    assert rows and any(r.gap_source for r in rows)
    assert all(r.alternate is False for r in rows) and all(r.tax_basis for r in rows)
