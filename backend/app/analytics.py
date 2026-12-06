"""First-party usage analytics (spec 22.5): device parse, truncated IP, local GeoIP lookup."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import ipaddress
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

from fastapi import Request
from geoip2.errors import GeoIP2Error
from maxminddb import InvalidDatabaseError
from user_agents import parse

from app.config import REPO_ROOT

log = logging.getLogger("pdesk.analytics")

if TYPE_CHECKING:
    from geoip2.database import Reader

ADMIN_PREFIX = os.getenv("ADMIN_PATH_PREFIX", "console")
_REDACT = re.compile(rf"^/{re.escape(ADMIN_PREFIX)}/[^/?#]+")


def redact(path: str) -> str:
    """AC-AD-02: the admin token never reaches logs or analytics."""
    return _REDACT.sub(f"/{ADMIN_PREFIX}/***", path)


def client_ip(request: Request) -> str:
    """Client address. With TRUST_PROXY_HEADERS=true the proxy-appended hop is used (TRUST_PROXY_HOPS from the right,
    default 1), never the client-controlled first entry. The proxy must append to X-Forwarded-For."""
    direct = request.client.host if request.client else "0.0.0.0"
    fwd = request.headers.get("x-forwarded-for")
    if not fwd or os.getenv("TRUST_PROXY_HEADERS", "false") != "true":
        return direct
    hops = [h.strip() for h in fwd.split(",") if h.strip()]
    try:
        n = max(1, int(os.getenv("TRUST_PROXY_HOPS", "1")))
    except ValueError:
        n = 1
    return hops[-n] if len(hops) >= n else (hops[0] if hops else direct)


def truncate_ip(ip: str) -> str:
    if os.getenv("ANALYTICS_STORE_FULL_IP", "false") == "true":
        return ip
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return "unknown"
    net = ipaddress.ip_network(f"{ip}/{24 if a.version == 4 else 48}", strict=False)
    return str(net.network_address)


_LINUX_FAMILIES = frozenset({"Linux", "Ubuntu", "Debian", "Fedora", "Red Hat", "SUSE", "openSUSE", "Linux Mint", "Arch Linux",
                             "CentOS", "Gentoo", "Mandriva", "Slackware", "Kubuntu", "Xubuntu"})


def _os_name(family: str, ua: str) -> str:
    """One of iOS, Android, Windows, macOS, Linux, ChromeOS (or the parser's own name for anything rarer)."""
    if "CrOS" in ua or family in ("Chrome OS", "ChromeOS"):
        return "ChromeOS"
    if family in ("Mac OS X", "Mac OS"):
        return "macOS"
    if family in ("iOS", "iPadOS"):
        return "iOS"
    if family.startswith("Windows"):
        return "Windows"
    return "Linux" if family in _LINUX_FAMILIES else family


def parse_ua(ua: str) -> dict[str, Any]:
    u = parse(ua or "")
    os_name = _os_name(u.os.family, ua or "")
    device = "mobile" if u.is_mobile else "tablet" if u.is_tablet else "bot" if u.is_bot else "desktop"
    browser = u.browser.family.replace("Mobile Safari", "Safari").replace("Chrome Mobile", "Chrome").replace(" Mobile", "")
    return {"os": os_name, "os_version": u.os.version_string, "device": device, "browser": browser,
            "browser_version": u.browser.version_string, "brand": u.device.brand, "model": u.device.model}


_GEO_ERRORS = (GeoIP2Error, InvalidDatabaseError, ValueError)


def geo_db_path() -> Path:
    return REPO_ROOT / os.getenv("GEOIP_DB_PATH", "data/geoip/GeoLite2-City.mmdb")


@lru_cache
def _geo_reader() -> Reader | None:
    path = geo_db_path()
    if not path.exists():
        return None
    import geoip2.database
    try:
        return geoip2.database.Reader(str(path))
    except (InvalidDatabaseError, OSError, ValueError) as exc:  # truncated or corrupt file: no location, never a 500
        log.warning("geoip: cannot open %s: %s", path.name, type(exc).__name__)
        return None


def geo_status() -> str:
    """One line for the admin console: whether locations resolve, with the attribution DB-IP Lite's licence requires."""
    r = _geo_reader()
    if r is None:
        return "No location database installed, so city and country show 'unknown' (make geoip-update)."
    if r.metadata().database_type.upper().startswith("DBIP"):
        return "City and country lookup is on (local database). IP Geolocation by DB-IP (https://db-ip.com)."
    return "City and country lookup is on (local database)."


def geo(ip: str) -> dict[str, Any]:
    r = _geo_reader()
    if r is None:
        return {"country": None, "city": None}
    try:
        g = r.city(ip)
        return {"country": g.country.name, "city": g.city.name}
    except _GEO_ERRORS:  # unknown/private address, invalid IP text, or a corrupt database: no location
        return {"country": None, "city": None}


def geo_full(ip: str) -> dict[str, Any]:
    """Country, region, city, coordinates and time zone from the local database (no external call)."""
    r = _geo_reader()
    out = {"country": None, "region": None, "city": None, "lat": None, "lon": None, "tz": None}
    if r is None:
        return out
    try:
        g = r.city(ip)
        sub = g.subdivisions.most_specific.name if g.subdivisions else None
        return {"country": g.country.name, "region": sub, "city": g.city.name, "lat": g.location.latitude,
                "lon": g.location.longitude, "tz": g.location.time_zone}
    except _GEO_ERRORS:
        return out


def place(ip: str) -> dict[str, Any]:
    """Country, state/region and city from the local database only (never an outside service); None when unknown."""
    g = geo_full(ip)
    return {"country": g["country"], "region": g["region"], "city": g["city"]}


def record_sign_in(db: Any, request: Request, user_id: str, method: str) -> None:
    """One sign_in_events row: truncated IP, local GeoIP place and the parsed device. Best effort: never blocks a sign-in."""
    from sqlalchemy.exc import SQLAlchemyError

    from app.models import SignInEvent
    if not analytics_allowed(request):
        return
    try:
        ip, ua = client_ip(request), parse_ua(request.headers.get("user-agent", ""))
        db.add(SignInEvent(user_id=user_id, method=method[:20], ip_trunc=truncate_ip(ip), device=ua["device"], os=ua["os"],
                           browser=(ua["browser"] or "")[:40] or None, **place(ip)))
        db.commit()
    except SQLAlchemyError:
        log.warning("could not record the sign-in", exc_info=True)
        db.rollback()


def analytics_allowed(request: Request) -> bool:
    """ANALYTICS_ENABLED master switch and Do Not Track (ANALYTICS_RESPECT_DNT)."""
    if os.getenv("ANALYTICS_ENABLED", "true").lower() == "false":
        return False
    if os.getenv("ANALYTICS_RESPECT_DNT", "true").lower() == "true" and (request.headers.get("dnt") == "1"
                                                                        or request.headers.get("sec-gpc") == "1"):
        return False
    return True


def session_id_for(request: Request, explicit: str | None) -> str:
    """Browser-provided session id, else a daily pseudonymous id from truncated IP + user agent."""
    import hashlib
    from datetime import date
    if explicit and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", explicit):
        return explicit
    base = f"{truncate_ip(client_ip(request))}|{request.headers.get('user-agent', '')}|{date.today().isoformat()}"
    return hashlib.sha256(base.encode()).hexdigest()[:32]


def upsert_session(db: Any, request: Request, events: list[dict[str, Any]], user_id: str | None, actor_type: str = "user",
                   meta: dict[str, Any] | None = None) -> str:
    """22.5 pipeline: one analytics_sessions row per browser session (duration, pages, entry/exit, geo, device, display)."""
    from datetime import datetime, timezone
    from app.models import AnalyticsSession
    meta = meta or {}
    sid = session_id_for(request, meta.get("session_id") or next((e.get("session_id") for e in events if e.get("session_id")), None))
    at = datetime.now(timezone.utc)
    row = db.get(AnalyticsSession, sid)
    ip = client_ip(request)
    if row is None:
        ua = parse_ua(request.headers.get("user-agent", ""))
        g = geo_full(ip)
        row = AnalyticsSession(id=sid, user_id=user_id, actor_type=actor_type, started_at=at, last_seen_at=at, ip_trunc=truncate_ip(ip),
                               os=ua["os"], os_version=(ua["os_version"] or None), device_type=ua["device"],
                               device_brand=ua.get("brand"), device_model=ua.get("model"), browser=ua["browser"],
                               browser_version=(ua["browser_version"] or None), country=g["country"], region=g["region"],
                               city=g["city"], lat=g["lat"], lon=g["lon"], tz=meta.get("tz") or g["tz"], pages=0, events=0,
                               entry_path=None, duration_s=0)
        db.add(row)
    started = row.started_at if row.started_at.tzinfo else row.started_at.replace(tzinfo=timezone.utc)
    row.last_seen_at = at
    row.duration_s = int((at - started).total_seconds())
    row.user_id = row.user_id or user_id
    row.events = (row.events or 0) + len(events)
    for e in events:
        path = str(e.get("path", ""))[:200] or None
        if e.get("name", "page_view") == "page_view":
            row.pages = (row.pages or 0) + 1
            row.entry_path = row.entry_path or path
            row.exit_path = path or row.exit_path
    for k in ("screen", "language", "theme"):
        v = meta.get(k) or next((e.get(k) for e in events if e.get(k)), None)
        if v:
            setattr(row, k, str(v)[:20])
    return sid
