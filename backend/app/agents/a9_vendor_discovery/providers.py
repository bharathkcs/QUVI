"""Vendor discovery providers (TRACK03 Step 7). Each one searches a public source and returns candidates with the URL the
fact was fetched from. All of them make outbound requests, so none runs unless VENDOR_DISCOVERY=on (off by default;
the owner approves outbound calls) and the provider's own key or switch is set:

- OpenCorporates company search (OPENCORPORATES_API_TOKEN; optional OPENCORPORATES_JURISDICTION, e.g. "in", "us_tx");
- AI web search (`web_search.py`, the OpenAI key Vendor trust already uses): dealers and distributors with cited links.

VENDOR_DISCOVERY is read from the process environment or the .env file (like every other setting).

Dealer locators and search engines are not wired: most forbid automated use or need a paid key. Captcha pages are never
scraped. A provider failure is reported as a warning by the agent, never turned into a guess.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx

from app.security import ssrf

OPENCORPORATES_URL = "https://api.opencorporates.com/v0.4/companies/search"
OPENCORPORATES_HOSTS = frozenset({"api.opencorporates.com"})
FETCH_TIMEOUT_S = 20.0
MAX_RESULTS = 30


@dataclass(frozen=True)
class Candidate:
    name: str
    url: str | None                  # the page the facts were fetched from; a candidate without one is dropped
    source_name: str
    website: str | None = None
    location: str | None = None
    snippet: str = ""                # the fetched text the relevance is judged on


class DiscoveryProvider:
    name = "provider"

    def search(self, query: dict[str, Any]) -> list[Candidate]:
        raise NotImplementedError


def discovery_on() -> bool:
    """Admin console > Features > Supplier search (the VENDOR_DISCOVERY environment variable is only its default)."""
    from app import runtime_config
    from app.llm.activities import truthy

    return truthy(runtime_config.get(None, "features.supplier_search"))


class OpenCorporatesProvider(DiscoveryProvider):
    """Company names matching the category words in the official registers OpenCorporates aggregates."""
    name = "OpenCorporates"

    def __init__(self, token: str, jurisdiction: str | None = None, client: httpx.Client | None = None) -> None:
        self.token, self.jurisdiction, self.client = token, jurisdiction, client

    def search(self, query: dict[str, Any]) -> list[Candidate]:
        params: dict[str, Any] = {"q": str(query.get("category", ""))[:80], "api_token": self.token, "per_page": MAX_RESULTS}
        if self.jurisdiction:
            params["jurisdiction_code"] = self.jurisdiction
        r = ssrf.safe_get(OPENCORPORATES_URL, allowed_hosts=OPENCORPORATES_HOSTS, params=params, client=self.client,
                          timeout=FETCH_TIMEOUT_S)
        r.raise_for_status()
        out = []
        for row in (r.json().get("results") or {}).get("companies") or []:
            c = row.get("company") or {}
            if not c.get("name") or not c.get("opencorporates_url"):
                continue
            status = c.get("current_status") or "status not stated"
            out.append(Candidate(name=str(c["name"]), url=str(c["opencorporates_url"]), source_name=self.name,
                                 location=c.get("registered_address_in_full") or c.get("jurisdiction_code"),
                                 snippet=f"{c['name']} ({status}, register {c.get('jurisdiction_code')})"))
        return out


def make_providers() -> list[DiscoveryProvider]:
    """The configured providers; empty unless VENDOR_DISCOVERY=on."""
    if not discovery_on():
        return []
    out: list[DiscoveryProvider] = []
    token = os.getenv("OPENCORPORATES_API_TOKEN", "").strip()
    if token:
        out.append(OpenCorporatesProvider(token, os.getenv("OPENCORPORATES_JURISDICTION") or None))
    from app.agents.a9_vendor_discovery import web_search
    if web_search.available():
        out.append(web_search.AIWebSearchProvider())
    return out
