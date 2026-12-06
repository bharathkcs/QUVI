"""Regression found by the blind-set run (E-02): rag/records.py::render crashed with a TypeError for
a vendor whose leveled_total is None (A3-01 not_comparable), so the Ask index could not be built
for any package with an unpriced gap (services.py builds it through the same function)."""
import json

from app.agents.a3_bid_leveling.agent import BidLevelingAgent
from app.rag.records import render
from tests.test_a3_build import FULL, bid


def _chunks(tmp_path):
    a = bid(tmp_path, "A", ["Freight to site is not included.", "Commissioning is included in our price.", "FAT is included.",
                            "Spares are included.", "Total: INR 3,00,00,000"])
    b = bid(tmp_path, "B", FULL + ["Total: INR 3,50,00,000"])
    env = BidLevelingAgent().run([a, b], package_code="T-1")
    return render(json.loads(env.model_dump_json()))


def test_render_does_not_crash_for_a_not_comparable_vendor(tmp_path):
    text = " ".join(c.text for c in _chunks(tmp_path))
    assert "Vendor B" in text


def test_record_says_the_vendor_is_not_ranked_and_why(tmp_path):
    text = " ".join(c.text for c in _chunks(tmp_path))
    assert "Vendor A" in text and "not ranked" in text.lower()
    assert "freight" in text.lower()


def test_record_never_invents_a_leveled_total_for_it(tmp_path):
    sentences = [c.text for c in _chunks(tmp_path) if "Vendor A" in c.text]
    assert sentences and not any("Leveled total price" in s for s in sentences)
