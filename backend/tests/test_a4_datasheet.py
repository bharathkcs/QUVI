"""A4 datasheet helpers: label/value split, parameter dictionary units, running headers (A4-03, A4-07, A4-08)."""
import pytest

from app.agents.a4_submittal.datasheet import split_label_value, unreadable_pages
from app.rules.parameters import alias_prefix, by_id, label_key, resolve, unit_fits


@pytest.mark.parametrize("text,want", [
    ("Rated voltage: 12 kV", ("Rated voltage", "12 kV")), ("Rated voltage 12 kV", ("Rated voltage", "12 kV")),
    ("Rated voltage = 12 kV", ("Rated voltage", "12 kV")), ("Enclosure IP54", ("Enclosure", "IP54")),
    ("Factory acceptance test included", ("Factory acceptance test", "included")), ("12 kV", ("", "12 kV")),
    ("Submittal - Vendor X", ("", "Submittal - Vendor X")),
])
def test_split_label_value(text, want):
    assert split_label_value(text) == want


def test_unit_fits_dimension():
    assert unit_fits(by_id("rated_voltage"), "kV") is True
    assert unit_fits(by_id("rated_voltage"), "kA") is False
    assert unit_fits(by_id("frequency"), "Hz") is True
    assert unit_fits(by_id("rated_power"), "MW") is True
    assert unit_fits(by_id("ip_rating"), "kV") is None
    assert unit_fits(by_id("rated_voltage"), None) is None


def test_label_key_and_prefix():
    assert label_key("Short-circuit  withstand (Ik)") == "short circuit withstand ik"
    assert alias_prefix("Rated voltage twelve kilovolt") == ("rated voltage", "twelve kilovolt")
    assert alias_prefix("Nothing known here") is None
    assert resolve("") is None and by_id("nope") is None


def test_running_header_does_not_hide_a_blank_page(tmp_path):
    from tests.test_a4_step3 import make_pdf
    doc = make_pdf(tmp_path / "s.pdf", [["Vendor X datasheet (SYNTHETIC)", "Rated voltage: 17.5 kV"],
                                       ["Vendor X datasheet (SYNTHETIC)"]])
    assert unreadable_pages(doc) == [2]
