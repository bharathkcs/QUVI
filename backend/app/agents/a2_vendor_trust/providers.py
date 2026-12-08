"""Registry provider plug-ins for A2 (spec 14, "Registry adapter interface").

`make_provider()` honours REGISTRY_MODE:
- mock (default, demo): MockRegistryProvider reading data/mock_registry/*.json (synthetic vendors only).
- live: LiveRegistryProvider composed of the configured public/licensed sources:
    * debarment CSV snapshots in DEBARMENT_LISTS_DIR (columns: name, source, date[, url]) - public lists kept
      with their source and snapshot date;
    * SAM.gov Exclusions API (US federal exclusions; SAM_GOV_API_KEY, free from api.data.gov);
    * RDAP domain registration date (rdap.org bootstrap) for domain_age, only when WHOIS_ENABLED=true.
  GST/MCA verification needs a licensed provider; none is wired, so those checks stay "not checked" (never "pass").
Captcha-protected pages are never scraped. Every live lookup failure degrades to "not checked".
"""
from __future__ import annotations
from typing import Any

import csv
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from rapidfuzz import fuzz

from app.agents.a2_vendor_trust.agent import MockRegistryProvider, RegistryProvider
from app.config import REPO_ROOT, get_settings
from app.security import ssrf

log = logging.getLogger("a2.providers")
SAM_URL = "https://api.sam.gov/entity-information/v4/exclusions"
RDAP_URL = "https://rdap.org/domain/{domain}"
SAM_HOSTS = frozenset({"api.sam.gov"})
RDAP_HOSTS = frozenset({"rdap.org"})                 # rdap.org redirects to the registry's server: any public host, re-checked
FETCH_TIMEOUT_S = 20.0
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com", "yahoo.co.in", "proton.me", "protonmail.com"}


def load_debarment_csvs(directory: str | Path) -> dict[str, Any]:
    """Merge every *.csv snapshot. Returns {"names": [...], "source": "...", "url": None, "entries": [...]}"""
    d = Path(directory)
    d = d if d.is_absolute() else REPO_ROOT / d
    entries: list[dict[str, Any]] = []
    if d.exists():
        for p in sorted(d.glob("*.csv")):
            with open(p, encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    if not row.get("name"):
                        continue
                    if not row.get("source") or not row.get("date"):
                        log.warning("debarment snapshot %s row without source/date ignored", p.name)
                        continue
                    entries.append({"name": row["name"].strip(), "source": row["source"].strip(), "date": row["date"].strip(),
                                    "url": (row.get("url") or "").strip() or None, "file": p.name,
                                    "gstin": (row.get("gstin") or "").strip().upper() or None,     # A2-02 optional columns
                                    "pan": (row.get("pan") or "").strip().upper() or None})
    sources = sorted({f"{e['source']} (snapshot {e['date']})" for e in entries})
    return {"names": [e["name"] for e in entries], "source": "; ".join(sources) or "no debarment snapshots configured",
            "url": None, "entries": entries}


def sam_exclusions(legal_name: str, api_key: str, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Exact-ish name search in SAM.gov exclusions. Returns matching records (empty list = not excluded)."""
    r = ssrf.safe_get(SAM_URL, allowed_hosts=SAM_HOSTS, client=client, timeout=FETCH_TIMEOUT_S,
                      params={"api_key": api_key, "exclusionName": legal_name, "page": 0, "size": 10})
    r.raise_for_status()
    data = r.json()
    rows = data.get("excludedEntity") or data.get("exclusionDetails") or []
    out = []
    for e in rows:
        name = (e.get("exclusionIdentification") or {}).get("entityName") or e.get("name") or ""
        if name and fuzz.token_set_ratio(name.lower(), legal_name.lower()) >= 95:
            out.append({"name": name, "type": (e.get("exclusionDetails") or {}).get("exclusionType")})
    return out


def rdap_domain_age_days(domain: str, client: httpx.Client | None = None, today: datetime | None = None) -> int | None:
    r = ssrf.safe_get(RDAP_URL.format(domain=quote(domain, safe="")), allowed_hosts=RDAP_HOSTS, client=client,
                      timeout=FETCH_TIMEOUT_S, redirect_any_public=True)      # W8: the domain comes from vendor input
    if r.status_code == 404:
        return None
    r.raise_for_status()
    for ev in r.json().get("events", []):
        if ev.get("eventAction") == "registration" and ev.get("eventDate"):
            reg = datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00"))
            return ((today or datetime.now(timezone.utc)) - reg).days
    return None


def _domain_of(identity: dict[str, Any]) -> str | None:
    if identity.get("website"):
        host = urlparse(identity["website"] if "//" in identity["website"] else "//" + identity["website"]).hostname
        if host:
            return str(host).removeprefix("www.")
    if identity.get("email") and "@" in identity["email"]:
        dom = identity["email"].split("@")[-1].lower()
        return None if dom in FREE_MAIL else dom
    return None


class LiveRegistryProvider(RegistryProvider):
    name = "live"

    def __init__(self, debarment_dir: str | None = None, sam_api_key: str | None = None, whois_enabled: bool | None = None,
                 client: httpx.Client | None = None):
        self.debarment_dir: str = debarment_dir or os.getenv("DEBARMENT_LISTS_DIR") or "data/debarment"
        s = get_settings()
        self.sam_api_key = sam_api_key if sam_api_key is not None else (os.getenv("SAM_GOV_API_KEY") or s.sam_gov_api_key)
        self.whois_enabled = whois_enabled if whois_enabled is not None else (
            os.getenv("WHOIS_ENABLED", str(s.whois_enabled)).lower() == "true")
        self.client = client

    def lookup(self, identity: dict[str, Any]) -> dict[str, Any] | None:
        """Per-vendor record. A2-05: SAM hits travel in the returned record (`debarment_extra`), never on the
        provider object, so one vendor's hits can never show up on the next vendor."""
        rec: dict[str, Any] = {}
        name = identity.get("legal_name")
        if name and self.sam_api_key:
            try:
                hits = sam_exclusions(name, self.sam_api_key, self.client)
                rec["debarment_extra"] = {"entries": [{"name": h["name"], "source": "SAM.gov Exclusions API"} for h in hits],
                                          "sources": ["SAM.gov Exclusions API"]}
            except Exception as e:                       # provider failure = not checked, never pass
                log.warning("SAM.gov lookup failed: %s", e)
        dom = _domain_of(identity)
        if dom and self.whois_enabled:
            try:
                age = rdap_domain_age_days(dom, self.client)
                if age is not None:
                    rec["domain"] = {"name": dom, "age_days": age, "source": "RDAP registration date (rdap.org)",
                                     "url": RDAP_URL.format(domain=dom)}
            except Exception as e:
                log.warning("RDAP lookup failed for %s: %s", dom, e)
        if name:
            from app.agents.a2_vendor_trust.web_research import research_supplier
            web = research_supplier(name, identity, dom)
            rec |= {k: v for k, v in web.items() if k not in rec}      # registry answers win over web findings
        return rec or None

    def debarment(self) -> dict[str, Any]:
        d = load_debarment_csvs(self.debarment_dir)
        return {"names": d["names"], "source": d["source"], "url": None, "entries": d["entries"], "loaded": bool(d["entries"])}


def make_provider() -> RegistryProvider:
    mode = (os.getenv("REGISTRY_MODE") or get_settings().registry_mode or "mock").lower()
    if mode == "live":
        return LiveRegistryProvider()
    return MockRegistryProvider()
