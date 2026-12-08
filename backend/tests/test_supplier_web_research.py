"""Supplier web research: the AI's findings become Vendor trust checks only when the page they cite was really cited by
the search. The OpenAI call is replaced by a fake transport; nothing leaves the machine. Synthetic company names only."""
from __future__ import annotations

import json
from datetime import date
from typing import Any

import httpx
import pytest

from app.agents.a2_vendor_trust import providers as a2p
from app.agents.a2_vendor_trust import web_research as wr
from app.agents.a2_vendor_trust.scorecard import build_scorecard

SOS = "https://sos.example.gov/business/acme-gensets"
COURT = "https://courts.example.gov/case/123"
OSHA = "https://osha.example.gov/establishment/987"
FAKE = "https://made-up.example.com/never-cited"


def _response(payload: dict[str, Any], cited: list[str]) -> dict[str, Any]:
    return {"output": [{"type": "web_search_call"}, {"type": "message", "content": [{
        "type": "output_text", "text": "Here it is:\n" + json.dumps(payload),
        "annotations": [{"type": "url_citation", "url": u} for u in cited]}]}]}


PAYLOAD = {
    "registration": {"status": "active", "year_formed": 2010, "url": SOS},
    "licences": [{"name": "Electrical contractor licence", "status": "active", "url": SOS}],
    "legal_cases": [{"summary": "Supplier sued for non-payment of a subcontractor", "kind": "non_payment", "url": COURT},
                    {"summary": "Invented case", "kind": "fraud", "url": FAKE}],
    "safety": {"violations": 2, "serious": 1, "summary": "2 OSHA violations in 2024, 1 serious", "url": OSHA},
    "address": {"type": "commercial", "url": FAKE},
    "certificates": [],
}


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    wr._CACHE.clear()


def test_only_cited_findings_are_kept() -> None:
    rec = wr.to_record(PAYLOAD, {SOS, COURT, OSHA}, today=date(2026, 12, 7))
    assert rec["company_registration"]["status"] == "active" and rec["company_registration"]["age_months"] == 192
    assert rec["company_registration"]["url"] == SOS and rec["company_registration"]["source"].endswith("sos.example.gov")
    assert rec["court_cases"]["cheating_cases"] == 1 and rec["court_cases"]["all_cases"] == 1        # the uncited case is dropped
    assert "address" not in rec                                                                     # its URL was never cited
    assert rec["certificates"] == [{"name": "Electrical contractor licence", "found": True,
                                    "source": "Web research (AI, cited): sos.example.gov", "url": SOS}]
    assert rec["safety_record"]["serious"] == 1


def test_no_citations_means_no_findings() -> None:
    assert wr.to_record(PAYLOAD, set()) == {}


def test_research_uses_the_transport_once_per_supplier_and_survives_bad_json() -> None:
    calls: list[dict[str, Any]] = []

    def fake(body: dict[str, Any]) -> dict[str, Any]:
        calls.append(body)
        return _response(PAYLOAD, [SOS, COURT, OSHA])
    first = wr.research_supplier("Acme Gensets (SYNTHETIC)", {"country": "US"}, "acme.example", transport=fake)
    again = wr.research_supplier("Acme Gensets (SYNTHETIC)", {"country": "US"}, "acme.example", transport=fake)
    assert first == again and len(calls) == 1 and calls[0]["tools"] == [{"type": "web_search"}]
    assert wr.research_supplier("Broken Co (SYNTHETIC)", {}, None, transport=lambda b: {"output": [{"content": [
        {"type": "output_text", "text": "no json here", "annotations": []}]}]}) == {}


def test_a_failing_call_is_not_checked_never_a_pass() -> None:
    def boom(body: dict[str, Any]) -> dict[str, Any]:
        raise httpx.ConnectError("network down")
    assert wr.research_supplier("Down Co (SYNTHETIC)", {}, None, transport=boom) == {}


def test_off_without_the_switch() -> None:
    assert wr.enabled() is False and wr.research_supplier("Any Co (SYNTHETIC)", {}, None) == {}


def test_live_provider_merges_web_findings_and_registry_answers_win(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wr, "research_supplier", lambda name, identity, dom: {
        "company_registration": {"status": "active", "age_months": 100, "source": "web", "url": SOS},
        "domain": {"age_days": 1, "source": "web", "url": SOS}})
    prov = a2p.LiveRegistryProvider(debarment_dir=str(tmp_path), sam_api_key="", whois_enabled=False)
    rec = prov.lookup({"legal_name": "Acme Gensets (SYNTHETIC)"})
    assert rec is not None and rec["company_registration"]["url"] == SOS


def test_safety_record_fills_the_safety_area() -> None:
    card = build_scorecard([], [], {"mode": "live", "checked_at": "2026-12-07T10:00:00Z",
                                    "safety_record": {"violations": 2, "serious": 1, "summary": "2 OSHA violations",
                                                      "source": "Web research (AI, cited): osha.example.gov", "url": OSHA}})
    safety = card["areas"]["safety"] if "areas" in card else card["safety"]
    assert safety["status"] == "fail" and safety["source_url"] == OSHA


def test_pages_the_search_opened_count_as_cited_and_fragments_are_ignored() -> None:
    resp = {"output": [{"type": "web_search_call", "action": {"sources": [{"url": "https://county.example.gov/minutes.pdf?utm_source=openai"}]}},
                       {"type": "message", "content": [{"type": "output_text", "annotations": [], "text": json.dumps({
                           "licences": [{"name": "Contractor licence ROC-1", "status": "active",
                                         "url": "https://county.example.gov/minutes.pdf#page=20"}],
                           "address": {"type": "commercial", "url": None}})}]}]}
    rec = wr.research_supplier("County Listed Co (SYNTHETIC)", {}, None, transport=lambda b: resp)
    assert rec["certificates"][0]["name"] == "Contractor licence ROC-1" and "address" not in rec
