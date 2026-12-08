"""Find suppliers: the AI web search provider keeps only cited companies, and the switch is read from settings (.env).
No real call is made: the transport is injected and the test suite runs without an API key."""
from __future__ import annotations

import json
from typing import Any

import pytest

from app.agents.a9_vendor_discovery import web_search
from app.agents.a9_vendor_discovery.agent import VendorDiscoveryAgent
from app.agents.a9_vendor_discovery.providers import discovery_on, make_providers
from app.config import get_settings

CITED = "https://dealer-one.example/generators"


def _response(companies: list[dict[str, Any]], cited: list[str]) -> dict[str, Any]:
    text = json.dumps({"companies": companies})
    notes = [{"type": "url_citation", "url": u} for u in cited]
    return {"output": [{"content": [{"type": "output_text", "text": text, "annotations": notes}]}]}


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    web_search._CACHE.clear()


def test_only_cited_companies_are_kept() -> None:
    sent: list[dict[str, Any]] = []
    rows = [{"name": "Dealer One Power (synthetic)", "website": "https://dealer-one.example", "location": "Tulsa, OK",
             "why": "Authorised diesel generator dealer", "url": CITED},
            {"name": "Made Up Gensets (synthetic)", "url": "https://not-cited.example/x"}]
    p = web_search.AIWebSearchProvider(transport=lambda body: sent.append(body) or _response(rows, [CITED]))
    found = p.search({"category": "diesel generator", "rating": "300 kW", "region": "Oklahoma"})
    assert [c.name for c in found] == ["Dealer One Power (synthetic)"]
    assert found[0].url == CITED and found[0].location == "Tulsa, OK"
    prompt = sent[0]["input"]
    assert "diesel generator" in prompt and "300 kW" in prompt and "Oklahoma" in prompt
    assert sent[0]["tools"] == [{"type": "web_search"}]


def test_a_repeat_search_is_answered_from_the_cache() -> None:
    calls: list[int] = []
    rows = [{"name": "Dealer One Power (synthetic)", "url": CITED}]
    p = web_search.AIWebSearchProvider(transport=lambda body: calls.append(1) or _response(rows, [CITED]))
    q = {"category": "generator", "rating": None, "region": "Texas"}
    assert p.search(q) == p.search(q) and len(calls) == 1


def test_the_agent_lists_cited_suppliers_with_their_link() -> None:
    rows = [{"name": "Dealer One Power (synthetic)", "location": "Tulsa, OK", "why": "diesel generator dealer", "url": CITED}]
    agent = VendorDiscoveryAgent(providers=[web_search.AIWebSearchProvider(transport=lambda b: _response(rows, [CITED]))])
    env = agent.run(category="diesel generator", region="Oklahoma").model_dump()
    assert [c["name"] for c in env["result"]["companies"]] == ["Dealer One Power (synthetic)"]
    assert env["result"]["companies"][0]["sources"][0]["url"] == CITED


def test_a_failed_search_is_a_warning_not_a_list() -> None:
    def boom(body: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("no credit")
    env = VendorDiscoveryAgent(providers=[web_search.AIWebSearchProvider(transport=boom)]).run(category="generator").model_dump()
    assert env["result"]["companies"] == [] and any("could not be searched" in w for w in env["warnings"])


def test_the_switch_is_read_from_settings_and_adds_the_ai_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VENDOR_DISCOVERY", raising=False)
    monkeypatch.delenv("OPENCORPORATES_API_TOKEN", raising=False)
    s = get_settings()
    monkeypatch.setattr(s, "vendor_discovery", "on")
    monkeypatch.setattr(s, "openai_api_key", "test-key-not-real")
    assert discovery_on() is True
    assert [p.name for p in make_providers()] == ["Web search (AI)"]
    monkeypatch.setattr(s, "openai_api_key", "")
    assert make_providers() == []
