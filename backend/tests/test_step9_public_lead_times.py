"""Step 9 (TRACK03 gap plan): Lead time from real public quotes. Every data point in datasets/lead_times_public.csv is a
statement read from a public document (URL, page, line, the printed words); Lead time shows the public P10-P90 with "based
on N public quotes, dated ..." when N is large enough, and lowers its confidence with a warning when N is small."""
from __future__ import annotations

import re

import pytest

from app.agents.a5_lead_time import public_quotes as pq
from app.agents.a5_lead_time.agent import LeadTimeAgent


def test_every_point_is_cited_and_matches_its_printed_words() -> None:
    rows = pq.load()
    assert len(rows) >= 15
    for r in rows:
        assert r["source_url"].startswith("https://") and r["quote_date"] and r["quote_text"], r["point_id"]
        assert int(r["page"]) >= 1 and int(r["line"]) >= 1
        nums = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", r["quote_text"])}
        if r["basis"] != "in stock (business days)":
            assert float(r["low_weeks"]) in nums and float(r["high_weeks"]) in nums, r["point_id"]


def test_family_of_a_category() -> None:
    assert pq.family("Diesel standby generator") == "generator"
    assert pq.family("Pad-mount transformer") == "transformer"
    assert pq.family("Automatic transfer switch") == "transfer switch"
    assert pq.family("MV switchgear") is None


def test_generator_range_from_enough_public_quotes() -> None:
    g = pq.public_range("Standby generator")
    assert g is not None and g["n"] >= 10 and g["enough"] is True
    assert g["p10"] <= g["p50"] <= g["p90"]
    assert g["dated_from"] <= g["dated_to"] and len(g["sources"]) == g["n"]
    assert "based on" in g["text"] and str(g["n"]) in g["text"]


def test_transformer_points_are_too_few_to_rely_on() -> None:
    t = pq.public_range("Pad-mount transformer")
    assert t is not None and t["n"] < pq.MIN_POINTS and t["enough"] is False


def test_unknown_family_has_no_public_range() -> None:
    assert pq.public_range("MV switchgear") is None


def _run(category: str) -> dict:
    return LeadTimeAgent().run("GEN-01", category, None, 20).model_dump(mode="json")


def test_lead_time_shows_the_public_range_when_n_is_enough() -> None:
    env = _run("Standby generator")
    pub = env["result"]["public_quotes"]
    assert pub["enough"] and pub["n"] >= 10
    assert "public quotes" in env["summary"]
    assert any(s.get("url", "").startswith("https://") for s in env["sources"])


def test_small_n_lowers_confidence_with_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    with_pub = _run("Pad-mount transformer")
    monkeypatch.setattr(pq, "load", lambda: [])
    without = _run("Pad-mount transformer")
    assert with_pub["result"]["public_quotes"]["enough"] is False
    assert with_pub["confidence"] < without["confidence"] or without["confidence"] == 0
    assert any("public quote" in w for w in with_pub["warnings"])
