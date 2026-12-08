"""Step 8 (TRACK03 gap plan): Alternatives beyond the local library. Catalogue datasheets found on the web are fetched,
read, compared with the spec line by line (Submittal check rules) and cited by URL; only cited products are shown. Off by
default (outbound). Synthetic datasheets served by a fake fetcher: nothing here touches the network."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.agents.a8_alternatives import web_catalogue as wc
from app.agents.a8_alternatives.agent import AlternativesAgent
from app.config import REPO_ROOT
from app.parsing.pdf import parse_pdf

D = REPO_ROOT / "sample_docs"
SPEC = parse_pdf(D / "spec_26_13_00_MV_switchgear.pdf")
SHEETS = {f"https://maker.example.test/{p.name}": p for p in sorted((D / "datasheets").glob("*.pdf"))}


class FakeSearch(wc.CatalogueSearch):
    name = "search (test)"

    def __init__(self, urls: list[str]) -> None:
        self.urls, self.queries = urls, []

    def find(self, query: str, limit: int) -> list[str]:
        self.queries.append(query)
        return self.urls[:limit]


def _fake_fetch(url: str) -> bytes:
    if url not in SHEETS:
        raise ValueError(f"{url}: not found")
    return Path(SHEETS[url]).read_bytes()


@pytest.fixture
def web_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALTERNATIVES_WEB_SEARCH", "on")
    monkeypatch.setattr(wc, "fetch_pdf", _fake_fetch)


def test_off_by_default_fetches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALTERNATIVES_WEB_SEARCH", raising=False)
    called: list[str] = []
    monkeypatch.setattr(wc, "fetch_pdf", lambda u: called.append(u) or b"")
    lib, notes = wc.web_library("switchgear", "15kV", searches=[FakeSearch(list(SHEETS))])
    assert lib == [] and called == [] and any("ALTERNATIVES_WEB_SEARCH" in n for n in notes)


def test_found_datasheets_are_compared_and_cited_by_url(web_on: None) -> None:
    search = FakeSearch(list(SHEETS))
    lib, notes = wc.web_library("switchgear", "15kV", searches=[search])
    assert len(lib) == len(SHEETS) and search.queries and "15kV" in search.queries[0]
    env = AlternativesAgent().run("SWG-01", SPEC, lib)
    cands = env.result.get("candidates") or env.result.get("alternatives") or []
    assert cands, env.result.keys()
    for c in cands:
        assert c["source_url"].startswith("https://maker.example.test/")      # every product cited by its URL
        assert c["checks"] and all("verdict" in x for x in c["checks"])        # compared line by line
        assert c["origin"] == "web"
    assert any(c["gaps"] for c in cands)                                         # shortfalls are listed, not hidden
    assert all(s.get("url") for s in env.sources if s.get("description") == "datasheet")


def test_a_page_that_cannot_be_read_is_a_note_not_a_product(web_on: None) -> None:
    lib, notes = wc.web_library("switchgear", "15kV", searches=[FakeSearch(["https://maker.example.test/missing.pdf"])])
    assert lib == [] and any("missing.pdf" in n for n in notes)


def test_duplicate_links_are_fetched_once(web_on: None) -> None:
    url = next(iter(SHEETS))
    lib, _ = wc.web_library("switchgear", "15kV", searches=[FakeSearch([url]), FakeSearch([url])])
    assert len(lib) == 1


def test_no_search_provider_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALTERNATIVES_WEB_SEARCH", "on")
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.delenv("CATALOGUE_URLS", raising=False)
    lib, notes = wc.web_library("switchgear", "15kV")
    assert lib == [] and any("no catalogue search" in n.lower() for n in notes)


def test_owner_listed_catalogue_urls_are_a_provider(web_on: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOGUE_URLS", ",".join(list(SHEETS)[:2]))
    lib, _ = wc.web_library("switchgear", "15kV")
    assert len(lib) == 2


def test_mcp_find_alternatives_has_search_web_flag() -> None:
    import inspect

    from app import mcp_server
    assert "search_web" in inspect.signature(mcp_server.find_alternatives).parameters
