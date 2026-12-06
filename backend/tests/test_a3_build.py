"""IMPROVEMENT_PLAN A3-01..A3-04: gap handling, labelled totals, alternates, currency.
All bids are synthetic one-page PDFs built here (no real vendors, no real prices)."""
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.parsing.pdf import parse_pdf
from app.rules.leveling_rules import detect_currencies, has_alternate, is_total_line


def make_pdf(path, lines):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return parse_pdf(path)


def bid(tmp_path, name, lines):
    return make_pdf(tmp_path / f"{name}.pdf", [f"Quotation - Vendor {name} (SYNTHETIC)"] + lines)


FULL = ["Freight to site is included in our price.", "Site testing and commissioning is included in our price.",
        "FAT is included in our price.", "Spares are included in our price.", "Validity 90 days. Delivery 20 weeks."]


def run(*docs):
    return BidLevelingAgent().run(list(docs), package_code="T-1")


def vend(env, key):
    return next(v for v in env.result["vendors"] if key in v["vendor"])


# ---- rule helpers
def test_total_line_detection():
    assert is_total_line("Grand Total: INR 4,00,00,000")
    assert is_total_line("Total bid price INR 3.9 Cr")
    assert not is_total_line("Bank guarantee of INR 10,00,00,000 will be provided")
    assert not is_total_line("Sub-total INR 1,00,000")


def test_alternate_detection():
    assert has_alternate("Alternate offer: INR 3.2 Cr")
    assert has_alternate("Alt. price INR 2 Cr")
    assert not has_alternate("Price INR 3 Cr")


def test_currency_detection():
    assert detect_currencies("Total USD 450,000") == {"USD"}
    assert detect_currencies("Total INR 45,00,000") == {"INR"}
    assert detect_currencies("Total EUR 10,000 and Rs. 5,000") == {"EUR", "INR"}


# ---- A3-02 labelled total beats the largest number
def test_total_comes_from_labelled_line_not_bank_guarantee(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Bank guarantee of INR 10,00,00,000 will be provided.", "Grand Total: INR 4,00,00,000"])
    b = bid(tmp_path, "B", FULL + ["Grand Total: INR 4,20,00,000"])
    env = run(a, b)
    assert vend(env, "A")["quoted_total"] == 40_000_000


# ---- A3-03 alternates are never the total
def test_alternate_offer_not_used_as_total(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Alternate offer: INR 5,20,00,000", "Total: INR 4,10,00,000"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 4,30,00,000"])
    env = run(a, b)
    assert vend(env, "A")["quoted_total"] == 41_000_000


# ---- A3-01 unpriced gap => not ranked, never wins
def test_unpriced_excluded_scope_without_peers_is_not_ranked(tmp_path):
    a = bid(tmp_path, "A", ["Freight to site is not included.", "Commissioning is included in our price.", "FAT is included.",
                            "Spares are included.", "Total: INR 3,00,00,000"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 3,50,00,000"])
    env = run(a, b)
    va = vend(env, "A")
    assert va["status"] == "not_comparable"
    assert va["leveled_total"] is None
    assert env.result["recommended"]["vendor"].startswith("Vendor B")
    assert any("freight" in q.lower() for q in env.result["clarification_drafts"])


def test_peer_median_plug_still_ranks_vendor(tmp_path):
    a = bid(tmp_path, "A", ["Freight to site is not included.", "Commissioning is included.", "FAT is included.",
                            "Spares are included.", "Total: INR 3,00,00,000"])
    b = bid(tmp_path, "B", FULL[1:] + ["Freight to site is charged separately at INR 20,00,000.", "Total: INR 3,50,00,000"])
    c = bid(tmp_path, "C", FULL[1:] + ["Freight to site is charged separately at INR 30,00,000.", "Total: INR 3,60,00,000"])
    env = run(a, b, c)
    va = vend(env, "A")
    assert va["status"] != "not_comparable"
    assert va["leveled_total"] == 30_000_000 + 2_500_000           # median of 20 lakh and 30 lakh


# ---- A3-04 currency
def test_foreign_currency_bid_blocked_not_dropped(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Total: USD 450,000"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 3,50,00,000"])
    env = run(a, b)
    va = vend(env, "A")
    assert va["status"] == "not_comparable"
    assert "CURRENCY_MISMATCH" in va["block_reasons"]
    assert env.result["recommended"]["vendor"].startswith("Vendor B")


def test_reason_for_blocked_vendor_is_listed(tmp_path):
    a = bid(tmp_path, "A", FULL + ["Total: USD 450,000"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 3,50,00,000"])
    env = run(a, b)
    assert any("currency" in w.lower() for w in env.warnings)
