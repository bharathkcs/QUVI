"""AI web search for Find suppliers (owner asked for supplier search on, 2026-12-08).

The same OpenAI web search that Vendor trust already uses for supplier checks (owner-approved 2026-12-07), asked a
different question: which companies make, sell or install this equipment near this region? Only the equipment
description, size and region are sent; no package, price or supplier data.

Rules (as for every discovery provider):
- a company is kept only when its link is one the search really cited; anything uncited is dropped, never guessed;
- one paid search per question, cached for the process, at most MAX_PER_DAY a day, skipped when the monthly AI budget
  is used up; a failed search is a warning in the result, never an invented list;
- tests inject the transport, so no real call is ever made from the test suite.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from app.agents.a2_vendor_trust.web_research import Transport, _norm, _openai_transport, _parse, _text_and_citations
from app.agents.a9_vendor_discovery.providers import Candidate, DiscoveryProvider
from app.config import get_settings

log = logging.getLogger("a9.web_search")
MAX_PER_DAY = 40
MAX_COMPANIES = 15
_CACHE: dict[str, list[Candidate]] = {}
_SPENT: dict[str, int] = {}

PROMPT = """You help a construction procurement team find suppliers to invite to bid. Search the public web for companies
that manufacture, distribute, sell or install: {category}{rating}{region}.
Prefer authorised dealers and distributors with a real company website; skip marketplaces, directories and job sites.

Answer with one JSON object and nothing else:
{{"companies": [{{"name": "...", "website": "https://...", "location": "city, state/country",
  "why": "one short line: what they supply, quoted from the page", "url": "the page you found this on"}}]}}
At most {limit} companies. Use [] when you found nothing. Never guess; never use a URL you did not open."""


def available() -> bool:
    """The AI web search runs when the console allows it for supplier search and an OpenAI key is saved."""
    from app.llm.activities import switch_on
    from app.llm.router import provider_key

    return switch_on("a9") and bool(provider_key("openai_api_key"))


def _candidates(data: dict[str, Any], urls: set[str]) -> list[Candidate]:
    out: list[Candidate] = []
    for c in data.get("companies") or []:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        url = str(c.get("url") or "")
        if not url.startswith("http") or _norm(url) not in urls:      # uncited -> dropped
            continue
        site = str(c.get("website") or "") or None
        out.append(Candidate(name=str(c["name"])[:120], url=url, source_name="Web search (AI, cited)",
                             website=site if site and site.startswith("http") else None,
                             location=str(c.get("location") or "")[:120] or None,
                             snippet=f"{c['name']}: {str(c.get('why') or '')[:300]}"))
    return out[:MAX_COMPANIES]


class AIWebSearchProvider(DiscoveryProvider):
    """Suppliers found by the AI's web search, each with the page it was cited from."""
    name = "Web search (AI)"

    def __init__(self, transport: Transport | None = None) -> None:
        self.transport = transport

    def _body(self, query: dict[str, Any]) -> dict[str, Any]:
        rating = f", size or rating {query['rating']}" if query.get("rating") else ""
        region = f", in or near {query['region']}" if query.get("region") else ""
        prompt = PROMPT.format(category=query.get("category", ""), rating=rating, region=region, limit=MAX_COMPANIES)
        from app.llm.activities import model_for

        model = (model_for("a9.search") or getattr(get_settings(), "supplier_research_model", "") or "gpt-4.1-mini").removeprefix("openai/")
        return {"model": model, "tools": [{"type": "web_search"}], "include": ["web_search_call.action.sources"], "input": prompt}

    def search(self, query: dict[str, Any]) -> list[Candidate]:
        key = "|".join(str(query.get(k) or "").lower() for k in ("category", "rating", "region"))
        if key in _CACHE:
            return _CACHE[key]
        if self.transport is None:
            from app.llm import router
            if router.budget_state() == "exhausted":
                raise RuntimeError("the monthly AI budget is used up")
            today = date.today().isoformat()
            if _SPENT.get(today, 0) >= MAX_PER_DAY:
                raise RuntimeError("today's supplier searches are used up")
            _SPENT[today] = _SPENT.get(today, 0) + 1
        resp = (self.transport or _openai_transport)(self._body(query))
        text, urls = _text_and_citations(resp)
        found = _candidates(_parse(text), urls)
        _CACHE[key] = found
        log.info("supplier web search: %s cited companies for %r", len(found), query.get("category"))
        return found
