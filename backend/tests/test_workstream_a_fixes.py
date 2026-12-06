"""Workstream A fixes: a typed 'could not read page N' for every agent that reads documents, the SHARED_SENTENCE collusion signal,
bid-extraction fixes found on the generation-3 sealed set, and Lead time bands for new categories and vendors with a record."""
import math
from datetime import date

import pymupdf
import pytest

from app.agents.a2_vendor_trust.agent import VendorTrustAgent
from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.agents.a4_submittal.agent import SubmittalAgent
from app.agents.a5_lead_time.agent import LeadTimeAgent
from app.agents.a5_lead_time.history import VENDOR_TAU, vendor_slip_shift, widen_for_shift
from app.parsing.pdf import parse_pdf, unreadable_report
from app.rules.collusion import collusion_screen
from tests.test_a3_build import FULL, bid, make_pdf, vend

TODAY = date(2026, 12, 4)


def _scan_only(path, monkeypatch):
    """A page that is only a picture of text, read with every OCR engine off."""
    monkeypatch.setenv("OCR_ENGINE", "off")
    src = pymupdf.open()
    p = src.new_page()
    p.insert_text((60, 100), "Grand Total: INR 4,00,00,000", fontsize=14)
    scan = pymupdf.open()
    sp = scan.new_page(width=p.rect.width, height=p.rect.height)
    sp.insert_image(sp.rect, pixmap=p.get_pixmap(dpi=120))
    scan.save(path)
    return parse_pdf(path)


def test_unreadable_page_is_typed_not_guessed(tmp_path, monkeypatch):
    doc = _scan_only(tmp_path / "scan.pdf", monkeypatch)
    assert doc.unreadable_pages == [1]
    rows, notes = unreadable_report([doc, None])
    assert rows[0]["page"] == 1 and "Could not read page 1 of scan.pdf" in notes[0]


def test_bid_leveling_reports_the_page_it_could_not_read(tmp_path, monkeypatch):
    scanned = _scan_only(tmp_path / "scan.pdf", monkeypatch)
    ok = bid(tmp_path, "A", FULL + ["Grand Total: INR 4,00,00,000"])
    env = BidLevelingAgent().run([scanned, ok], package_code="T-1")
    assert env.result["unreadable_pages"][0]["document"] == "scan.pdf"
    assert any("Could not read page 1 of scan.pdf" in w for w in env.warnings)
    assert vend(env, "A")["quoted_total"] == 40_000_000          # the readable bid is still leveled


def test_vendor_trust_and_submittal_check_report_unreadable_pages(tmp_path, monkeypatch):
    scanned = _scan_only(tmp_path / "scan.pdf", monkeypatch)
    trust = VendorTrustAgent().run("Vendor X (synthetic)", docs=[scanned])
    assert trust.result["unreadable_pages"][0]["page"] == 1
    spec = make_pdf(tmp_path / "spec.pdf", ["Section 26 13 00 (SYNTHETIC)", "1.1 Rated voltage: minimum 15 kV"])
    env = SubmittalAgent().run(spec, scanned, item_code="T-1")
    assert env.result["overall"] != "APPROVED" and env.result["unreadable_pages"] == [1]


def test_shared_sentence_is_a_collusion_signal():
    sentence = "We confirm that all prices quoted herein remain firm and fixed until the date of final commissioning"
    bids = [{"vendor": "A", "lines": [], "text": f"{sentence}. Contact sales@a.example", "total": 100.0},
            {"vendor": "B", "lines": [], "text": f"{sentence}. Contact bids@b.example", "total": 150.0},
            {"vendor": "C", "lines": [], "text": "Prices are firm. Contact c@c.example", "total": 190.0}]
    kinds = {s["type"] for p in collusion_screen(bids, history=None) for s in p["signals"]}
    assert kinds == set() or "SHARED_SENTENCE" not in kinds       # one signal alone never flags a pair
    both = [{**bids[0], "total": 100.0, "lines": [(f"i{i}", 100.0 + i) for i in range(10)]},
            {**bids[1], "total": 110.0, "lines": [(f"i{i}", 100.0 + i) for i in range(10)]}, bids[2]]
    pairs = collusion_screen(both)
    assert pairs and "SHARED_SENTENCE" in {s["type"] for s in pairs[0]["signals"]}


# ---------------------------------------------------------------- Lead time
def _lt(**kw):
    args = dict(item_code="X-1", category="Widget", rating_class=None, vendor_quote_weeks=20, manufacturer_region=None,
                order_date=date(2026, 8, 10), today=TODAY)
    args.update(kw)
    return LeadTimeAgent().run(**args).result


def test_new_category_band_is_wider_than_a_known_one():
    new = _lt()
    assert new["method"] == "quote_only" and new["abstained"]
    w = new["weeks"]
    assert w["p10"] / 20 <= 0.80 and w["p90"] / 20 >= 1.45          # widened for a category with no calibration rows


def test_vendor_record_moves_and_widens_a_new_category_band():
    slow = [{"quoted_weeks": 20, "actual_weeks": 20 * math.exp(0.4)}] * 4        # four late orders (3 are enough now)
    base, late = _lt(), _lt(vendor="Vendor S (synthetic)", vendor_history=slow)
    assert late["method"] == "quote_only" and late["weeks"]["p50"] > base["weeks"]["p50"]
    assert late["vendor_shift"]["n"] == 4 and late["vendor_shift"]["weight"] > 0


def test_vendor_with_two_orders_uses_the_category_value():
    s = vendor_slip_shift([{"quoted_weeks": 10, "actual_weeks": 14}] * 2, 0.05, "V")
    assert s["weight"] == 0.0 and s["log_shift"] == 0.05


def test_vendor_shift_error_includes_vendor_to_vendor_spread():
    one_vendor_value = [{"quoted_weeks": 10, "actual_weeks": 12}] * 10             # no scatter at all within the vendor
    s = vendor_slip_shift(one_vendor_value, 0.05, "V")
    assert s["shift_se"] == pytest.approx((1 - s["weight"]) * VENDOR_TAU)           # what the category mean still contributes
    wide = widen_for_shift({"p10": 8.0, "p50": 10.0, "p90": 13.0}, s["shift_se"])
    assert wide["p10"] < 8.0 and wide["p90"] > 13.0 and wide["p50"] == 10.0


# ---------------------------------------------------------------- Bid leveling extraction (generation-3 findings)
def _bid_from(tmp_path, lines):
    from app.agents.a3_bid_leveling.extract import extract_bid
    return extract_bid(make_pdf(tmp_path / "b.pdf", lines), None)


def test_scanned_style_run_together_words_still_give_total_delivery_and_vendor(tmp_path):
    vb = _bid_from(tmp_path, ["Quotation-TestWorks(synthetic)", "Total price for the complete scope(ex-GST):INR 4,12,35,000",
                              "Delivery:32weeksfromreceiptofapproveddrawings.", "Warranty:24monthsfromcommissioning."])
    assert vb.quoted_total == 41_235_000
    assert "TestWorks" in vb.name


def test_vendor_name_is_not_the_buyer_or_a_boilerplate_line(tmp_path):
    vb = _bid_from(tmp_path, ["SYNTHETIC TEST DOCUMENT - fictional company, not a real offer", "Quotation - Gopuram Pumps & Valves (synthetic)",
                              "Grand Total: INR 1,00,000"])
    assert vb.name.lower().startswith("gopuram")
