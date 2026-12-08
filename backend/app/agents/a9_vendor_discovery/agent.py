"""Vendor discovery (TRACK03 Step 7): who could supply this? Ranked companies from public-source providers.

Rules: every company row carries at least one fetched URL (rows without one are dropped and counted); the same company
from several sources is merged (name without legal suffix, or website domain); a company seen in only one source is
flagged ONLY_ONE_SOURCE (sources counted by site); relevance is judged only on the fetched text (category / rating / certification words, region
in the location), never assumed. No provider configured -> insufficient data with the reason, nothing invented.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from app.agents.a3_bid_leveling.extract import canonical_vendor
from app.agents.a9_vendor_discovery.providers import Candidate, DiscoveryProvider, make_providers
from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band

MAX_COUNT = 25
OFF_REASON = ("Supplier search is not set up on this server: it needs VENDOR_DISCOVERY=on and a search source "
              "(the OpenAI key for AI web search, or OPENCORPORATES_API_TOKEN).")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset({"and", "the", "for", "of", "with", "type", "kv", "kw"})


@dataclass
class _Company:
    name: str
    website: str | None = None
    location: str | None = None
    hits: list[Candidate] = field(default_factory=list)


def _domain(url: str | None) -> str | None:
    host = urlparse(url if url and "//" in url else f"//{url or ''}").hostname
    return host.removeprefix("www.") if host else None


def _key(c: Candidate) -> str:
    return canonical_vendor(c.name) or (_domain(c.website) or c.name.lower())


def _merge(cands: list[Candidate]) -> list[_Company]:
    by_key: dict[str, _Company] = {}
    by_site: dict[str, _Company] = {}
    for c in cands:
        site = _domain(c.website)
        comp = by_key.get(_key(c)) or (by_site.get(site) if site else None)
        if comp is None:
            comp = by_key[_key(c)] = _Company(c.name, c.website, c.location)
        comp.hits.append(c)
        comp.website, comp.location = comp.website or c.website, comp.location or c.location
        if site:
            by_site[site] = comp
    return list(by_key.values())


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 1 and w not in _STOP}


def _why(comp: _Company, q: dict[str, Any]) -> tuple[list[str], float]:
    """Reasons this company is relevant (only from fetched text) and a 0..1 relevance score."""
    text = " ".join([comp.name] + [h.snippet for h in comp.hits]).lower()
    why, score = [], 0.0
    cat = _terms(q["category"])
    if cat and len(cat & _terms(text)) >= max(1, len(cat) // 2):
        why.append(f"mentions {q['category']}")
        score += 0.4
    if q.get("rating") and re.sub(r"\s+", "", q["rating"].lower()) in re.sub(r"\s+", "", text):
        why.append(f"mentions {q['rating']}")
        score += 0.2
    certs = [c for c in q.get("certifications") or [] if re.sub(r"\s+", "", c.lower()) in re.sub(r"\s+", "", text)]
    if certs:
        why.append("certification " + ", ".join(certs))
        score += 0.1
    if q.get("region") and q["region"].lower() in (comp.location or "").lower():
        why.append(f"located in {q['region']}")
        score += 0.3
    return why, score


def _row(comp: _Company, q: dict[str, Any], book: SourceBook) -> dict[str, Any]:
    why, rel = _why(comp, q)
    srcs = {h.url: h for h in comp.hits if h.url}
    sids = [book.add({"type": "web", "url": u, "description": f"{h.source_name}: {u}", "publisher": h.source_name})
            for u, h in srcs.items()]
    n = len({_domain(u) for u in srcs})                 # independent sources = different sites, not different pages
    flags = ["ONLY_ONE_SOURCE"] if n < 2 else []
    conf = round(min(0.9, 0.2 + 0.4 * rel + (0.2 if n >= 2 else 0.0)), 2)
    return {"name": comp.name, "website": comp.website, "location": comp.location,
            "why_relevant": "; ".join(why) or "name match only", "relevance": round(rel, 2),
            "sources": [{"name": h.source_name, "url": u} for u, h in srcs.items()], "source_ids": sids,
            "confidence": conf, "flags": flags}


class VendorDiscoveryAgent(BaseAgent):
    code, name, version = "A9", "vendor_discovery", "1.0.0"

    def __init__(self, providers: list[DiscoveryProvider] | None = None) -> None:
        self.providers = make_providers() if providers is None else providers

    def _gather(self, q: dict[str, Any], warnings: list[str]) -> list[Candidate]:
        cands: list[Candidate] = []
        for p in self.providers:
            try:
                cands += p.search(q)
            except (OSError, httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:   # provider down / quota / bad JSON
                warnings.append(f"{p.name} could not be searched ({type(e).__name__}); its results are missing.")
        dropped = [c for c in cands if not c.url]
        if dropped:
            warnings.append(f"{len(dropped)} result(s) without a source link were dropped.")
        return [c for c in cands if c.url]

    def run(self, category: str, rating: str | None = None, region: str | None = None,
            certifications: list[str] | None = None, count: int = 10) -> Envelope:
        t0 = time.perf_counter()
        if not category.strip():
            raise ValueError("a category is needed (for example 'pad-mount transformer')")
        limit = max(1, min(int(count), MAX_COUNT))
        q: dict[str, Any] = {"category": category.strip()[:120], "rating": (rating or "").strip()[:40] or None,
             "region": (region or "").strip()[:80] or None, "certifications": [c[:40] for c in certifications or []][:10],
             "count": limit}
        book, warnings = SourceBook(), list[str]()
        comps = _merge(self._gather(q, warnings))
        ranked = sorted((_row(c, q, book) for c in comps), key=lambda r: (-r["relevance"], -len(r["sources"]), r["name"]))
        rows = ranked[:limit]
        return self._envelope(q, rows, book, warnings, t0)

    def _envelope(self, q: dict[str, Any], rows: list[dict[str, Any]], book: SourceBook, warnings: list[str],
                  t0: float) -> Envelope:
        off = not self.providers
        conf = round(sum(r["confidence"] for r in rows) / len(rows), 2) if rows else 0.0
        summary = (OFF_REASON if off else f"{len(rows)} possible supplier(s) for {q['category']}"
                   + (f" near {q['region']}" if q["region"] else "") + "; each with its source link.")
        return Envelope(agent=self.agent_id, agent_version=self.version, run_id=self.new_run_id(),
                        subject={"type": "category", "id": q["category"], "code": q["category"]},
                        status="insufficient_data" if not rows else "needs_human", summary=summary,
                        result={"query": q, "companies": rows, "providers": [p.name for p in self.providers]},
                        confidence=conf, confidence_band=band(conf),
                        handoff_reason=OFF_REASON if off else ("No company found in the configured sources." if not rows
                                                               else "Check each company before inviting it."),
                        sources=book.items, warnings=warnings,
                        run_meta=RunMeta(latency_ms=int((time.perf_counter() - t0) * 1000)))
