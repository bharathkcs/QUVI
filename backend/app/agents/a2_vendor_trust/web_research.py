"""Supplier web research (owner-approved, 2026-12-07): the AI searches the public web for a supplier and returns only
findings it can cite, which Vendor trust turns into its usual checks.

What it looks for, for construction suppliers and subcontractors:
- business registration with the state / national registry (active, inactive, dissolved) and year formed;
- contractor / trade licences (state licensing boards);
- lawsuits, liens, fraud or non-payment claims, debarments;
- workplace-safety record (OSHA inspections and violations);
- whether the address is a real business site;
- quality / safety certificates (ISO 9001, ISO 45001) with an issuer listing.

Rules:
- every finding needs a source URL, and that URL must be one the search actually cited (a `url_citation` annotation);
  a finding without one is dropped, never shown as a result;
- one call per supplier name + domain, cached for the process; skipped when the monthly AI budget is used up;
- switched by SUPPLIER_WEB_RESEARCH=on and an OpenAI key; off in tests (the transport is injected there).
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import date
from typing import Any, TypeGuard

import httpx

from app.config import get_settings

log = logging.getLogger("a2.web_research")
OPENAI_URL = "https://api.openai.com/v1/responses"
TIMEOUT_S = 90
DEFAULT_MODEL = "gpt-4.1-mini"
_CACHE: dict[str, dict[str, Any]] = {}
MAX_PER_DAY = 30           # hard cap on paid searches per day (~$0.03 each), whatever the monthly AI budget says
_SPENT: dict[str, int] = {}
Transport = Callable[[dict[str, Any]], dict[str, Any]]

PROMPT = """You check suppliers for a construction procurement team. Search the public web for this company and report
only facts you found on a page you cite. Company: {name}. Website / email domain: {domain}. Address: {address}.
Country: {country}.

Look for: (1) its business registration record (state secretary of state or national company registry): status and
year formed; (2) contractor or trade licences and their status; (3) lawsuits, liens, fraud or non-payment claims,
debarment or exclusion; (4) workplace-safety record (e.g. OSHA inspections, violations, fines); (5) whether the address
is a commercial site or a home / virtual office; (6) ISO 9001 / ISO 45001 or similar certificates listed by an issuer.

Answer with one JSON object and nothing else:
{{"registration": {{"status": "active|inactive|dissolved|not_found", "year_formed": 2001, "url": "..."}} or null,
 "licences": [{{"name": "...", "status": "active|expired|suspended|not_found", "url": "..."}}],
 "legal_cases": [{{"summary": "...", "kind": "fraud|non_payment|breach|debarment|other", "url": "..."}}],
 "safety": {{"violations": 0, "serious": 0, "summary": "...", "url": "..."}} or null,
 "address": {{"type": "commercial|residential|virtual", "url": "..."}} or null,
 "certificates": [{{"name": "ISO 9001", "listed": true, "url": "..."}}]}}
Use null or [] when you found nothing. Never guess; never use a URL you did not open."""


def enabled() -> bool:
    """On when the admin console (or SUPPLIER_WEB_RESEARCH) switches it on and an OpenAI key is saved."""
    from app.llm.activities import switch_on
    from app.llm.router import provider_key

    return switch_on("a2web") and bool(provider_key("openai_api_key"))


def _model(default: str) -> str:
    """The console's model for this activity (an 'openai/' prefix is dropped: this calls OpenAI directly)."""
    from app.llm.activities import model_for

    return (model_for("a2web.research") or default).removeprefix("openai/")


def _openai_transport(body: dict[str, Any]) -> dict[str, Any]:
    from app.llm.router import provider_key

    key = provider_key("openai_api_key")
    r = httpx.post(OPENAI_URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT_S)
    r.raise_for_status()
    out: dict[str, Any] = r.json()
    return out


def _norm(url: str) -> str:
    """Compare links without the #fragment, tracking tags (utm_*, e.g. the search's own ?utm_source=openai) or a final '/'."""
    base, _, query = url.split("#", 1)[0].partition("?")
    keep = "&".join(q for q in query.split("&") if q and not q.lower().startswith("utm_"))
    return base.rstrip("/") + (f"?{keep}" if keep else "")


def _text_and_citations(resp: dict[str, Any]) -> tuple[str, set[str]]:
    """The answer text and every page the search really returned: inline citations plus the web search's own sources."""
    text, urls = "", set()
    for item in resp.get("output", []):
        urls |= {_norm(x["url"]) for x in ((item.get("action") or {}).get("sources") or []) if x.get("url")}
        for part in item.get("content", []) or []:
            if part.get("type") == "output_text":
                text += part.get("text", "")
                urls |= {_norm(a["url"]) for a in part.get("annotations", []) if a.get("type") == "url_citation" and a.get("url")}
    return text, urls


def _parse(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    return data if isinstance(data, dict) else {}


def _cited(x: Any, urls: set[str]) -> TypeGuard[dict[str, Any]]:
    return isinstance(x, dict) and _norm(str(x.get("url") or "")) in urls and str(x.get("url")).startswith("http")


def _source(url: str) -> str:
    host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    return f"Web research (AI, cited): {host}"


def to_record(data: dict[str, Any], urls: set[str], today: date | None = None) -> dict[str, Any]:
    """Map cited findings onto Vendor trust's registry record keys; anything uncited is dropped."""
    today = today or date.today()
    rec: dict[str, Any] = {}
    reg = data.get("registration")
    if _cited(reg, urls) and reg.get("status") in ("active", "inactive", "dissolved", "not_found"):
        status = {"dissolved": "struck_off", "inactive": "struck_off"}.get(reg["status"], reg["status"])
        year = reg.get("year_formed")
        age = (today.year - int(year)) * 12 if isinstance(year, int) and 1800 < year <= today.year else -1
        rec["company_registration"] = {"status": status, "age_months": age, "source": _source(reg["url"]), "url": reg["url"]}
    cases = [c for c in data.get("legal_cases") or [] if _cited(c, urls)]
    serious = [c for c in cases if c.get("kind") in ("fraud", "non_payment", "debarment")]
    if cases:
        rec["court_cases"] = {"cheating_cases": len(serious), "all_cases": len(cases), "items": cases,
                              "source": _source(cases[0]["url"]), "url": cases[0]["url"]}
    certs = [{"name": c.get("name"), "found": c.get("status", "active") == "active" if "status" in c else bool(c.get("listed")),
              "source": _source(c["url"]), "url": c["url"]}
             for c in (data.get("licences") or []) + (data.get("certificates") or []) if _cited(c, urls)]
    if certs:
        rec["certificates"] = certs
    addr = data.get("address")
    if _cited(addr, urls) and addr.get("type") in ("commercial", "residential", "virtual"):
        rec["address"] = {"type": "residential" if addr["type"] != "commercial" else "commercial",
                          "source": _source(addr["url"]), "url": addr["url"]}
    safety = data.get("safety")
    if _cited(safety, urls):
        rec["safety_record"] = {"violations": int(safety.get("violations") or 0), "serious": int(safety.get("serious") or 0),
                                "summary": str(safety.get("summary") or "")[:300], "source": _source(safety["url"]), "url": safety["url"]}
    return rec


def research_supplier(name: str, identity: dict[str, Any], domain: str | None = None,
                      transport: Transport | None = None) -> dict[str, Any]:
    """The cited record for one supplier ({} when off, over budget, or nothing could be cited)."""
    if transport is None and not enabled():
        return {}
    from app.llm import router
    if transport is None and router.budget_state() == "exhausted":
        log.warning("supplier web research skipped: monthly AI budget used up")
        return {}
    key = f"{name.lower().strip()}|{domain or ''}"
    if key in _CACHE:
        return _CACHE[key]
    today = date.today().isoformat()
    if transport is None and _SPENT.get(today, 0) >= MAX_PER_DAY:
        log.warning("supplier web research skipped: daily cap of %s searches reached", MAX_PER_DAY)
        return {}
    _SPENT[today] = _SPENT.get(today, 0) + 1
    s = get_settings()
    body = {"model": _model(getattr(s, "supplier_research_model", "") or DEFAULT_MODEL), "tools": [{"type": "web_search"}],
            "include": ["web_search_call.action.sources"],
            "input": PROMPT.format(name=name, domain=domain or "unknown", address=identity.get("address") or "unknown",
                                   country=identity.get("country") or "unknown")}
    try:
        resp = (transport or _openai_transport)(body)
    except (httpx.HTTPError, ValueError, KeyError) as e:   # a failed lookup is "not checked", never a pass
        log.warning("supplier web research failed for %s: %s", name, e)
        return {}
    text, urls = _text_and_citations(resp)
    rec = to_record(_parse(text), urls)
    _CACHE[key] = rec
    return rec
