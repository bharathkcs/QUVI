"""News / weather providers for A6 (spec A6 step 2, section 14). Live clients follow the spec's
query shapes; base URLs come from settings (NEWSAPI_BASE_URL, GDELT_DOC_API_URL, OPEN_METEO_BASE_URL),
weather thresholds and risk keywords from config/watch.yaml (overridable in the admin console, watch.*).
DemoFeedProvider replays a local synthetic feed (demo/offline). `live_providers()` builds the configured set."""
from __future__ import annotations
from typing import Any

import json
import logging
import os
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import yaml

from app.config import REPO_ROOT, ConfigError, load_yaml
from app.errors import DB_ERRORS
from app.security import ssrf

FETCH_TIMEOUT_S = 20.0
NEWSAPI_DEFAULT = "https://newsapi.org/v2"
GDELT_DEFAULT = "https://api.gdeltproject.org/api/v2/doc/doc"
OPEN_METEO_DEFAULT = "https://api.open-meteo.com/v1/forecast"


def _setting(env: str, default: str) -> str:
    return os.getenv(env) or default


def _watch_cfg() -> dict[str, Any]:
    try:
        cfg = load_yaml("watch.yaml")
    except (OSError, yaml.YAMLError, ConfigError):  # no or unreadable watch.yaml: built-in defaults plus admin overrides
        logging.getLogger("a6.providers").warning("config/watch.yaml unavailable; using defaults", exc_info=True)
        cfg = {}
    for k, path in (("watch.keywords", ("risk_keywords",)), ("watch.gust_kmh_severity_6", ("weather", "gust_kmh_severity_6")),
                    ("watch.gust_kmh_severity_8", ("weather", "gust_kmh_severity_8"))):     # admin overrides (22.3 places and routes)
        v = _runtime(k)
        if v:
            if len(path) == 1:
                cfg[path[0]] = v
            else:
                cfg.setdefault(path[0], {})[path[1]] = v
    return cfg


def _runtime(key: str) -> Any:
    """Admin-console value of `key` (reads the database: runtime_config.get(None, ...) only sees the cache)."""
    try:
        from sqlalchemy.orm import sessionmaker

        from app import runtime_config
        from app.db import get_engine
        with sessionmaker(get_engine())() as db:
            return runtime_config.get(db, key)
    except DB_ERRORS:
        logging.getLogger("a6.providers").warning("runtime config %s unavailable", key, exc_info=True)
        return None


def allowed_hosts() -> frozenset[str]:
    """W8 SSRF allowlist: the hosts of the configured news/weather bases (RSS feeds are allowlisted per feed)."""
    bases = (_setting("NEWSAPI_BASE_URL", NEWSAPI_DEFAULT), _setting("GDELT_DOC_API_URL", GDELT_DEFAULT),
             _setting("OPEN_METEO_BASE_URL", OPEN_METEO_DEFAULT))
    return frozenset(h for h in (ssrf.host_of(b) for b in bases) if h)


def risk_keywords() -> list[str]:
    return _watch_cfg().get("risk_keywords") or ["closed", "closure", "attack", "strike", "cyclone", "storm", "fire", "blockade",
                                                 "suspended", "halted", "congestion"]


def disruption_terms() -> str:
    return "(" + " OR ".join(risk_keywords()) + ")"


DISRUPTION_TERMS = "(closed OR closure OR attack OR strike OR cyclone OR storm OR fire OR blockade OR suspended OR halted OR congestion)"


class Provider:
    name = "base"

    def fetch(self, aliases: list[str], since: datetime | None) -> list[dict[str, Any]]:
        """Return articles: {url, title, description, published_at, source}."""
        raise NotImplementedError


class NewsAPIProvider(Provider):
    name = "newsapi"

    def fetch(self, aliases: list[str], since: datetime | None) -> list[dict[str, Any]]:
        q = "(" + " OR ".join(f'"{a}"' for a in aliases) + f") AND {disruption_terms()}"
        base = _setting("NEWSAPI_BASE_URL", NEWSAPI_DEFAULT).rstrip("/")
        r = ssrf.safe_get(f"{base}/everything", allowed_hosts=allowed_hosts(), headers={"X-Api-Key": os.environ["NEWSAPI_KEY"]},
                          timeout=FETCH_TIMEOUT_S,
                          params={"q": q, "from": since.isoformat() if since else None, "sortBy": "publishedAt", "language": "en", "pageSize": 100})
        r.raise_for_status()
        # store only title, URL, source, published time, description (spec 14)
        return [{"url": a["url"], "title": a["title"] or "", "description": a.get("description") or "", "published_at": a["publishedAt"],
                 "source": a["source"]["name"]} for a in r.json().get("articles", [])]


class GDELTProvider(Provider):
    name = "gdelt"

    def fetch(self, aliases: list[str], since: datetime | None) -> list[dict[str, Any]]:
        q = "(" + " OR ".join(f'"{a}"' for a in aliases) + ") (closed OR attack OR strike OR cyclone OR fire OR suspended)"
        r = ssrf.safe_get(_setting("GDELT_DOC_API_URL", GDELT_DEFAULT), allowed_hosts=allowed_hosts(), timeout=FETCH_TIMEOUT_S,
                          params={"query": q, "mode": "ArtList", "format": "json", "timespan": "1h", "maxrecords": 250})
        r.raise_for_status()
        return [{"url": a["url"], "title": a.get("title", ""), "description": "", "published_at": a.get("seendate", ""),
                 "source": a.get("domain", "")} for a in r.json().get("articles", [])]


def _iso_date(pub: str) -> str:
    """RFC 2822 pubDate as ISO-8601 UTC; an unparseable value is kept as written (shown, never dropped)."""
    if not pub:
        return ""
    try:
        return parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, IndexError):
        return pub


class RSSProvider(Provider):
    """WATCH_EXTRA_RSS_FEEDS: comma-separated RSS 2.0 / Atom URLs (e.g. maritime advisories you trust)."""
    name = "rss"

    def __init__(self, feeds: list[str] | None = None):
        raw = os.getenv("WATCH_EXTRA_RSS_FEEDS", "")
        extra: list[str] = (_runtime("watch.extra_rss_feeds") or []) if feeds is None else []
        self.feeds = feeds if feeds is not None else [u.strip() for u in raw.split(",") if u.strip()] + list(extra)

    @staticmethod
    def _parse(xml: str, feed_url: str) -> list[dict[str, Any]]:
        root = ET.fromstring(xml)
        out = []
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for it in root.iter("item"):
            pub = _iso_date(it.findtext("pubDate") or "")
            out.append({"url": (it.findtext("link") or "").strip(), "title": (it.findtext("title") or "").strip(),
                        "description": (it.findtext("description") or "").strip(), "published_at": pub, "source": feed_url})
        for it in root.findall("a:entry", ns):
            link = it.find("a:link", ns)
            out.append({"url": (link.get("href") or "") if link is not None else "", "title": (it.findtext("a:title", "", ns) or "").strip(),
                        "description": (it.findtext("a:summary", "", ns) or "").strip(), "published_at": it.findtext("a:updated", "", ns),
                        "source": feed_url})
        return out

    def fetch(self, aliases: list[str], since: datetime | None) -> list[dict[str, Any]]:
        al = [a.lower() for a in aliases]
        arts = []
        feed_hosts = frozenset(h for h in (ssrf.host_of(u) for u in self.feeds) if h)
        for url in self.feeds:                           # W8: each feed host is its own allowlist; redirects re-checked
            r = ssrf.safe_get(url, allowed_hosts=feed_hosts, timeout=FETCH_TIMEOUT_S, redirect_any_public=True)
            r.raise_for_status()
            for a in self._parse(r.text, url):
                text = (a["title"] + " " + a["description"]).lower()
                if any(x in text for x in al) and a["url"]:
                    arts.append(a)
        return arts


class OpenMeteoProvider:
    """Gust thresholds from config/watch.yaml -> weather events (severity 6 at >= 90 km/h, 8 at >= 120 km/h by default;
    still needs corroboration from news or an official warning before any push alert)."""
    name = "open-meteo"

    def events_for(self, point: dict[str, Any]) -> list[dict[str, Any]]:
        w = _watch_cfg().get("weather", {})
        t6, t8 = float(w.get("gust_kmh_severity_6", 90)), float(w.get("gust_kmh_severity_8", 120))
        r = ssrf.safe_get(_setting("OPEN_METEO_BASE_URL", OPEN_METEO_DEFAULT), allowed_hosts=allowed_hosts(), timeout=FETCH_TIMEOUT_S, params={
            "latitude": point["lat"], "longitude": point["lon"], "hourly": "wind_gusts_10m,wind_speed_10m,precipitation",
            "forecast_days": int(w.get("forecast_days", 2))})
        r.raise_for_status()
        gust = max(r.json()["hourly"]["wind_gusts_10m"] or [0])
        if gust < t6:
            return []
        return [{"url": f"https://open-meteo.com/?lat={point['lat']}&lon={point['lon']}", "source": "open-meteo.com",
                 "title": f"Forecast wind gusts {gust:.0f} km/h at {point['name']} within 48 h",
                 "description": "weather warning: strong winds forecast", "published_at": datetime.now(timezone.utc).isoformat(),
                 "forecast_severity": 8 if gust >= t8 else 6}]


class DemoFeedProvider(Provider):
    name = "demo_feed"

    def __init__(self, path: Path | None = None):
        self.path = path or REPO_ROOT / "data/demo_feed/articles_SYNTHETIC.json"

    def fetch(self, aliases: list[str], since: datetime | None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        arts = json.loads(self.path.read_text())["articles"]
        al = [a.lower() for a in aliases]
        return [a for a in arts if any(x in (a["title"] + " " + a["description"]).lower() for x in al)]


def live_providers() -> list[Provider]:
    """News providers configured for this deployment (NFR-13: none when offline mode is on)."""
    if os.getenv("FEATURE_OFFLINE_MODE", "false").lower() == "true":
        return []
    out: list[Provider] = []
    if os.getenv("NEWSAPI_KEY"):
        out.append(NewsAPIProvider())
    if os.getenv("GDELT_ENABLED", "true").lower() == "true":
        out.append(GDELTProvider())
    rss = RSSProvider()
    if rss.feeds:
        out.append(rss)
    return out
