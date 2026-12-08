"""Step 7 (TRACK03 gap plan): Vendor discovery. Ranked companies from pluggable public-source providers; every row carries
at least one fetched URL; duplicates merged; a company seen in only one source is flagged; off by default (outbound).
Synthetic providers and companies only: nothing here touches the network."""
from __future__ import annotations

from typing import Any

import pytest

from app.agents.a9_vendor_discovery.agent import VendorDiscoveryAgent
from app.agents.a9_vendor_discovery.providers import Candidate, DiscoveryProvider, discovery_on, make_providers


class FakeProvider(DiscoveryProvider):
    def __init__(self, name: str, rows: list[Candidate], fail: bool = False) -> None:
        self.name, self.rows, self.fail = name, rows, fail
        self.queries: list[dict[str, Any]] = []

    def search(self, query: dict[str, Any]) -> list[Candidate]:
        self.queries.append(query)
        if self.fail:
            raise OSError("provider down")
        return self.rows


def _c(name: str, url: str | None, text: str, location: str = "Chennai, Tamil Nadu", website: str | None = None) -> Candidate:
    return Candidate(name=name, website=website, location=location, snippet=text, url=url, source_name="registry (test)")


REG = FakeProvider("registry (test)", [
    _c("Northwind Coils Pvt Ltd (synthetic)", "https://registry.example.test/nw", "pad-mount transformer maker, 500 kVA, ISO 9001",
       website="https://northwind.example.test"),
    _c("Bluebird Electricals (synthetic)", "https://registry.example.test/bb", "switchgear and pad-mount transformer dealer"),
    _c("No Link Traders (synthetic)", None, "pad-mount transformer"),
    _c("Faraway Power (synthetic)", "https://registry.example.test/fp", "pad-mount transformer", location="Hamburg, Germany"),
])
DEALERS = FakeProvider("dealer locator (test)", [
    _c("NORTHWIND COILS PRIVATE LIMITED (synthetic)", "https://dealers.example.test/nw", "authorised transformer dealer",
       website="https://www.northwind.example.test/"),
])
QUERY = {"category": "pad-mount transformer", "rating": "500 kVA", "region": "Tamil Nadu", "certifications": ["ISO 9001"], "count": 10}


def _run(providers: list[DiscoveryProvider], **q: Any) -> dict[str, Any]:
    env = VendorDiscoveryAgent(providers=providers).run(**{**QUERY, **q})
    return env.model_dump(mode="json")


def test_rows_are_ranked_merged_and_sourced() -> None:
    env = _run([REG, DEALERS])
    rows = env["result"]["companies"]
    names = [r["name"] for r in rows]
    assert names[0].startswith("Northwind Coils")                     # two sources, rating + region + cert match
    assert sum("northwind" in n.lower() for n in names) == 1           # merged across providers
    nw = rows[0]
    assert len(nw["sources"]) == 2 and all(s["url"].startswith("https://") for s in nw["sources"])
    assert {"name", "website", "location", "why_relevant", "sources", "confidence", "flags"} <= set(nw)
    assert "500 kVA" in nw["why_relevant"] and "Tamil Nadu" in nw["why_relevant"]
    assert env["sources"] and all(s.get("url") for s in env["sources"])


def test_every_row_has_a_fetched_url() -> None:
    rows = _run([REG])["result"]["companies"]
    assert all(r["sources"] and r["sources"][0]["url"] for r in rows)
    assert not any("No Link" in r["name"] for r in rows)


def test_one_source_is_flagged_and_less_confident() -> None:
    rows = {r["name"]: r for r in _run([REG, DEALERS])["result"]["companies"]}
    bb = rows["Bluebird Electricals (synthetic)"]
    assert "ONLY_ONE_SOURCE" in bb["flags"]
    nw = next(r for n, r in rows.items() if n.startswith("Northwind"))
    assert "ONLY_ONE_SOURCE" not in nw["flags"] and nw["confidence"] > bb["confidence"]


def test_outside_the_region_ranks_last() -> None:
    rows = _run([REG])["result"]["companies"]
    assert rows[-1]["name"].startswith("Faraway")


def test_count_limits_the_list() -> None:
    assert len(_run([REG, DEALERS], count=1)["result"]["companies"]) == 1


def test_a_failing_provider_is_a_warning_not_a_crash() -> None:
    env = _run([FakeProvider("broken (test)", [], fail=True), REG])
    assert env["result"]["companies"] and any("broken (test)" in w for w in env["warnings"])


def test_no_provider_says_so_and_invents_nothing() -> None:
    env = _run([])
    assert env["status"] == "insufficient_data" and env["result"]["companies"] == []
    assert "VENDOR_DISCOVERY" in (env["handoff_reason"] or "")


def test_discovery_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VENDOR_DISCOVERY", raising=False)
    assert discovery_on() is False and make_providers() == []


def test_a_category_is_required() -> None:
    with pytest.raises(ValueError):
        VendorDiscoveryAgent(providers=[REG]).run(category=" ")


def test_mcp_discover_vendors_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import mcp_server
    from app.db import init_db
    init_db()                                                    # as mcp_server.main() does at start-up
    monkeypatch.delenv("VENDOR_DISCOVERY", raising=False)
    out = mcp_server.discover_vendors("pad-mount transformer", "500 kVA", "Tamil Nadu")
    assert out["status"] == "insufficient_data" and out["result"]["companies"] == []


def test_rest_discover_needs_sign_in_and_answers() -> None:
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as anon:
        assert anon.post("/api/v1/agents/discover-vendors", json={"category": "transformer"}).status_code == 401
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Step7 Tester", "email": "step7@example.com"})
        r = c.post("/api/v1/agents/discover-vendors", json={"category": "transformer", "region": "Tamil Nadu"})
        assert r.status_code == 200 and r.json()["result"]["companies"] == []
