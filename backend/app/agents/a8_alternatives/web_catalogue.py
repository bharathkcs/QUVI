"""Alternatives beyond the local library (TRACK03 Step 8): manufacturer datasheets found on the web.

`web_library(category, rating)` returns extra library entries `(ParsedDocument, meta)` for the Alternatives agent, which
then reads each datasheet, compares it with the spec line by line (Submittal check rules) and cites it by `source_url`.
Only PDFs that were fetched and read become candidates; anything else is a note. Everything here makes outbound
requests, so nothing runs unless ALTERNATIVES_WEB_SEARCH=on (off by default; the owner approves outbound calls) and a
search source is configured:

- CATALOGUE_URLS: comma-separated datasheet PDF links the owner chose (manufacturer catalogue pages);
- BRAVE_SEARCH_API_KEY: Brave Search API, query "<category> <rating> datasheet filetype:pdf" (paid key).
"""
from __future__ import annotations

import os
from typing import Any

import httpx

from app.agents.a1_intake.files import UploadRejected, check_files
from app.parsing.pdf import ParsedDocument
from app.security import ssrf

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
BRAVE_HOSTS = frozenset({"api.search.brave.com"})
TIMEOUT_S = 20.0
MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_SHEETS = 6


def web_search_on() -> bool:
    return os.getenv("ALTERNATIVES_WEB_SEARCH", "off").strip().lower() in ("on", "true", "1", "yes")


class CatalogueSearch:
    name = "search"

    def find(self, query: str, limit: int) -> list[str]:
        raise NotImplementedError


class ListedCatalogues(CatalogueSearch):
    """The owner's own list of datasheet links (CATALOGUE_URLS): no search engine involved."""
    name = "catalogue list"

    def __init__(self, urls: list[str]) -> None:
        self.urls = urls

    def find(self, query: str, limit: int) -> list[str]:
        return self.urls[:limit]


class BraveSearch(CatalogueSearch):
    name = "Brave Search"

    def __init__(self, key: str, client: httpx.Client | None = None) -> None:
        self.key, self.client = key, client

    def find(self, query: str, limit: int) -> list[str]:
        r = ssrf.safe_get(BRAVE_URL, allowed_hosts=BRAVE_HOSTS, params={"q": f"{query} datasheet filetype:pdf", "count": limit},
                          headers={"X-Subscription-Token": self.key, "Accept": "application/json"}, client=self.client,
                          timeout=TIMEOUT_S)
        r.raise_for_status()
        rows = (r.json().get("web") or {}).get("results") or []
        return [str(x["url"]) for x in rows if str(x.get("url", "")).lower().split("?")[0].endswith(".pdf")][:limit]


def searches() -> list[CatalogueSearch]:
    out: list[CatalogueSearch] = []
    listed = [u.strip() for u in os.getenv("CATALOGUE_URLS", "").split(",") if u.strip().startswith("https://")]
    if listed:
        out.append(ListedCatalogues(listed))
    if os.getenv("BRAVE_SEARCH_API_KEY", "").strip():
        out.append(BraveSearch(os.environ["BRAVE_SEARCH_API_KEY"].strip()))
    return out


def fetch_pdf(url: str) -> bytes:
    """One datasheet, through the SSRF guard (public hosts on every redirect hop, size capped)."""
    r = ssrf.safe_get(url, allowed_hosts=None, timeout=TIMEOUT_S, max_bytes=MAX_PDF_BYTES, redirect_any_public=True)
    r.raise_for_status()
    return bytes(r.content)


def _read(url: str, category: str) -> tuple[ParsedDocument, dict[str, Any]]:
    from app.agents.stateless import parse_upload
    name = url.rstrip("/").rsplit("/", 1)[-1][:120] or "datasheet.pdf"
    data = fetch_pdf(url)
    safe = check_files([(name, data)])
    if len(safe) != 1 or safe[0].kind != "pdf":
        raise ValueError(f"{name}: not a PDF datasheet")
    return parse_upload(name, data, "pdf"), {"source_url": url, "category": category, "origin": "web"}


def _links(query: str, finders: list[CatalogueSearch], notes: list[str]) -> list[str]:
    urls: list[str] = []
    for s in finders:
        try:
            urls += [u for u in s.find(query, MAX_SHEETS) if u not in urls]
        except (OSError, httpx.HTTPError, ValueError, KeyError) as e:
            notes.append(f"{s.name} could not be searched ({type(e).__name__}).")
    return urls[:MAX_SHEETS]


def web_library(category: str, rating: str | None,
                searches: list[CatalogueSearch] | None = None) -> tuple[list[tuple[ParsedDocument, dict[str, Any]]], list[str]]:
    """(library entries, notes). Off, or no search configured: no entries and a note saying why."""
    if not web_search_on():
        return [], ["Web search for alternatives is off (outbound): set ALTERNATIVES_WEB_SEARCH=on to allow it."]
    finders = globals()["searches"]() if searches is None else searches
    if not finders:
        return [], ["No catalogue search is configured: set CATALOGUE_URLS or BRAVE_SEARCH_API_KEY."]
    notes: list[str] = []
    lib: list[tuple[ParsedDocument, dict[str, Any]]] = []
    for url in _links(" ".join(x for x in (category, rating) if x), finders, notes):
        try:
            lib.append(_read(url, category))
        except (OSError, httpx.HTTPError, ValueError, UploadRejected, RuntimeError) as e:
            notes.append(f"{url}: not used ({str(e)[:120]}).")
    return lib, notes
