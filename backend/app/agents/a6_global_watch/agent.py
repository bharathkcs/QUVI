"""A6 Global Watch (spec section 9, A6).

relevance (gazetteer) -> rubric classification (LLM seam; deterministic rubric
here) -> corroboration by distinct registrable domains -> single-source cap 7
(AC-11.1 / AC-A6.2) -> resolution -> item mapping -> alert routing (BR-40)."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.config import load_yaml

if TYPE_CHECKING:
    from app.llm.router import LLMResult

_WATCH = load_yaml("watch.yaml")                     # config/watch.yaml is the single source (spec 18)
ALERT_MIN_INDEPENDENT_SOURCES = int(_WATCH["corroboration"]["min_independent_sources"])
SINGLE_SOURCE_CAP = int(_WATCH["corroboration"]["single_source_cap"])

# Rubric (matches the dataset card): category -> (severity, delay_low, delay_high)
RUBRIC = {cat: (int(r["severity"]), int(r["delay_low"]), int(r["delay_high"])) for cat, r in _WATCH["rubric"].items()}

def _R(p: str) -> re.Pattern[str]:  # noqa: N802 - short name keeps the rubric table below readable
    return re.compile(p, re.I)


_ATTACK = _R(r"\b(attack\w*|armed boarding|gunmen|rocket|missile|drone|strikes? on|struck by|fire[sd]? on|shot at|pirates?|seize[sd]?|hijack\w*|gunboats?|vessel strikes?)\b")  # noqa: E501
_LABOUR = _R(r"\b(walkout|stoppage|industrial action|labour action|labor action|warning strike|dockers|union|dock workers|lashers|truckers|hauliers|crane (crews|operators)|strike (from|notice|next|planned)|call strike|give notice|vote for)\b")  # noqa: E501
_PARTIAL = _R(r"\b(some|few|fewer|reduced|restricted|slow(s|ed|er)?|trim\w*|partial\w*|daylight|cut(ting)? frequency|additional checks|extra checks|delays? of a day)\b")  # noqa: E501
_CLOSE = _R(r"\b(closed|closes|closure|shut\w*|sealed|blocked|frozen|halt\w*|suspend\w*|stops? all|stopped|barred|may pass|no (tankers|vessels?|ships)|not allowed|blockade|on hold)\b")  # noqa: E501
_CYCLONE = _R(r"\b(cyclone|typhoon|hurricane)\b")
_LANDFALL = _R(r"\b(landfall|crosses coast|came ashore|slams|strikes|hit the|hits|makes landfall|made landfall)\b")
_FIRE = _R(r"\b(fire|blaze|gutted|explosion)\b")
_PLANT = _R(r"\b(factory|plant|works|mill|maker|manufacturer|assembly line)\b")
_WARN = _R(r"\b(warning|alert|advisory|forecast)\b")
_CONGEST = _R(r"\b(congestion|congested|queue\w*|occupancy|backlog|waiting time|wait longer|crowded|yard utilisation|berthing delays)\b")
_CUSTOMS = _R(r"\b(customs|tariff code|hs (code|classification)|import documentation|documentation rule|importers?|clearance)\b")
_MINOR = _R(r"\b(brief\w*|few (extra )?hours|short|minor|glitch|outage|fixed|restored|resolved by|small knock-on|handful)\b")
_RESOLVED = _R(r"(?<!no )(?<!without )\b(reopened|reopens|has reopened|resumed|resumes|lifted|traffic restored|back to normal|all clear)\b")


def points() -> list[dict[str, Any]]:
    pts: list[dict[str, Any]] = load_yaml("geo_points.yaml")["points"]
    return pts


def _has(term: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(term)}\b", text, re.I) is not None


def match_locations(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Every known place named in the text (A6-06), in config order, and the aliases left unmapped because several
    places share the name and the text gives no single country context (A6-05: e.g. Hyderabad IN / PK)."""
    hits: dict[str, list[dict[str, Any]]] = {}                   # matched alias (lower) -> places it names
    shown: dict[str, str] = {}
    for p in points():
        for a in sorted(p["aliases"], key=len, reverse=True):
            if _has(a, text):
                hits.setdefault(a.lower(), []).append(p)
                shown.setdefault(a.lower(), a)
                break
    found, ambiguous = [], []
    for alias, ps in hits.items():
        if len(ps) > 1 or ps[0].get("country_context"):
            same_name = [q for q in points() if alias in (x.lower() for x in q["aliases"])]
            ctx = [q for q in same_name if any(_has(c, text) for c in q.get("country_context", []))]
            if len(same_name) > 1 and len(ctx) != 1:
                ambiguous.append(shown[alias])
                continue
            ps = ctx or ps
        found += [q for q in ps if q not in found]
    order = {p["code"]: i for i, p in enumerate(points())}
    return sorted(found, key=lambda p: order[p["code"]]), ambiguous


def match_location(text: str) -> dict[str, Any] | None:
    """The single best place (a chokepoint wins over a port or city); None when nothing or only an ambiguous name."""
    found, _ = match_locations(text)
    return next((p for p in found if p["kind"] == "chokepoint"), found[0] if found else None)


_WORD = re.compile(r"[a-z0-9]+")


def _tokens(title: str) -> list[str]:
    return _WORD.findall(title.lower())


def near_duplicate(a: str, b: str, jaccard: float = 0.8, first_words: int = 12) -> bool:
    """A6-02: the same story syndicated on another site (normalised token Jaccard >= 0.8 or the same first 12 words)."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if len(ta) >= first_words and ta[:first_words] == tb[:first_words]:
        return True
    sa, sb = set(ta), set(tb)
    return len(sa & sb) / len(sa | sb) >= jaccard


def world_version(events: list[dict[str, Any]]) -> str:
    """A6-07: hash of the event set a run saw, so a recommendation can be replayed against the same world state."""
    keys = ("group_id", "location_code", "category", "status", "lifecycle", "severity_final", "sources_count", "first_seen", "last_seen")
    rows = sorted(json.dumps({k: e.get(k) for k in keys}, sort_keys=True, default=str) for e in events)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _parse_ts(ts: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def classify(text: str, kind: str | None) -> tuple[str, str]:
    """Deterministic rubric classifier (LLM_FAST seam). Returns (category, status)."""
    status = "resolved" if _RESOLVED.search(text) else "reported"
    if _ATTACK.search(text) and not _LABOUR.search(text):
        return "armed_attack_shipping", status
    if _LABOUR.search(text):
        return "strike_announced", "speculative" if re.search(r"\b(plan\w*|vote|notice|next week|from (monday|tuesday|friday))\b", text, re.I) else status  # noqa: E501
    if _FIRE.search(text) and _PLANT.search(text):
        return "factory_fire", status
    if _CYCLONE.search(text) and _LANDFALL.search(text):
        return "cyclone_landfall", status
    if _WARN.search(text) and re.search(r"\b(wind|gust|rain|storm|fog|visibility|weather)\b", text, re.I) and not _CLOSE.search(text):
        return "weather_warning", "speculative"
    if _CUSTOMS.search(text):
        return "customs_change", status
    if _PARTIAL.search(text) and not re.search(r"\b(indefinite\w*|until further notice|no reopening|all (commercial )?(transits|traffic|vessels?|shipping))\b", text, re.I):  # noqa: E501
        return "partial_disruption" if kind == "chokepoint" else ("minor_delay" if _MINOR.search(text) else "congestion"), status
    if _CLOSE.search(text) and not _MINOR.search(text):
        return ("chokepoint_closure" if kind == "chokepoint" else "port_closure"), status
    if _MINOR.search(text) and re.search(r"\b(delay\w*|outage|glitch|breakdown|maintenance|slowdown|pauses?|fixed|resolved|restored)\b", text, re.I):
        return "minor_delay", status
    if _CONGEST.search(text):
        return "congestion", status
    return "irrelevant", status


def _ai_on() -> bool:
    """agents.A6.use_ai (off by default): only then may Global Watch ask the AI to sort an article."""
    from app import runtime_config
    return bool(runtime_config.get(None, "agents.A6.use_ai"))


def llm_classify(text: str, fallback_loc: dict[str, Any], run_id: str | None = None) -> tuple[str, Any, dict[str, Any] | None, LLMResult] | None:
    """Rubric classification with `a6.classify_event` (LLM_FAST). Used only if the evidence quote is in the article
    and the location is a known place; severity and delay always come from the rubric. Returns
    (category, status, location, llm_result) or None (use the deterministic classifier)."""
    from app.llm import router
    from app.llm.router import Source
    from app.trust.grounding import verified_in
    if not _ai_on():                                                 # owner 2026-12-08: Global Watch uses rules only
        return None
    if not router.prompt_available("a6.classify_event"):
        return None
    pts = points()
    res = router.try_complete("a6.classify_event", {"rubric": _WATCH.get("rubric_prompt", ""), "categories": list(RUBRIC),
                                                    "places": [{"code": p["code"], "name": p["name"]} for p in pts]},
                              sources=[Source("N1", text, file="news")], run_id=run_id)
    if res is None:
        return None
    ec = res.data
    if not ec.evidence_quote or not verified_in(ec.evidence_quote, text) or ec.category not in RUBRIC:
        return ("_unverified", None, None, res)
    cat = ec.category if ec.is_relevant else "irrelevant"
    loc = next((p for p in pts if p["code"] == ec.location_code), None) or fallback_loc
    return cat, ec.status, loc, res


def registrable_domain(url: str, source: str | None = None) -> str:
    host = (urlparse(url).hostname or source or "").lower()
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "gov", "ac", "net") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


@dataclass
class WatchEvent:
    group_id: str
    location_code: str
    location: str
    category: str
    severity_raw: int
    severity_final: int
    status: str
    delay_low: int
    delay_high: int
    first_seen: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    affected_items: list[str] = field(default_factory=list)
    alert_channels: list[str] = field(default_factory=list)
    last_seen: str = ""
    lifecycle: str = "open"                       # A6-03: open -> resolved -> reopened -> resolved
    lifecycle_history: list[dict[str, Any]] = field(default_factory=list)
    window_hours: int = 24
    exposures: dict[str, str] = field(default_factory=dict)      # item code -> "route" | "plant"

    def counted_sources(self) -> list[dict[str, Any]]:
        """Sources that corroborate: not a syndicated copy (A6-02) and within `window_hours` of the latest report (A6-01)."""
        fresh = [s for s in self.sources if not s.get("syndicated")]
        last = _parse_ts(self.last_seen)
        if last is None:
            return fresh
        cutoff = last - timedelta(hours=self.window_hours)
        return [s for s in fresh if (_parse_ts(s["published_at"]) or last) >= cutoff]

    @property
    def sources_count(self) -> int:
        return len({s["domain"] for s in self.counted_sources()})

    @property
    def syndicated_count(self) -> int:
        return sum(1 for s in self.sources if s.get("syndicated"))

    def advance(self, status: str, ts: str) -> None:
        """A6-03 state machine; reports arrive in date order, so the latest dated report wins."""
        if status == "resolved":
            nxt = "resolved"
        elif self.lifecycle == "resolved":
            nxt = "reopened"
        else:
            nxt = self.lifecycle
        if nxt != self.lifecycle or not self.lifecycle_history:
            self.lifecycle_history.append({"state": nxt, "at": ts})
        if nxt == "resolved":
            self.status = "resolved"
        elif self.lifecycle == "resolved":
            self.status = status                  # reopened: the new report's status
        self.lifecycle = nxt
        self.last_seen = max(self.last_seen, ts)


def route_channels(sev: int) -> list[str]:
    """BR-40: >= 6 dashboard; >= 8 email + SMS/WhatsApp; 10 adds a voice call."""
    ch = []
    if sev >= 6:
        ch.append("dashboard")
    if sev >= 8:
        ch += ["email", "sms"]
    if sev >= 10:
        ch.append("voice")
    return ch


def why_chain(ev: WatchEvent, items: list[dict[str, Any]], delay_caused: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A6-07: event -> route / plant -> package -> days at risk -> A7 delay caused, one entry per affected item."""
    pkg_of = {it["code"]: it.get("package") for it in items}
    out = []
    for code in ev.affected_items:
        exp = ev.exposures.get(code, "route")
        days = (delay_caused or {}).get(code)
        pkg = pkg_of.get(code)
        out.append({"item": code, "package": pkg, "exposure": exp, "place": ev.location,
                    "days_at_risk": {"low": ev.delay_low, "high": ev.delay_high}, "a7_delay_caused_days": days,
                    "chain": [f"event: {ev.location} {ev.category}", f"{exp}: {ev.location}", f"package: {pkg or 'not set'}",
                              f"days at risk: {ev.delay_low}-{ev.delay_high}",
                              f"A7 delay caused: {days:g} days" if days is not None else "A7 delay caused: not computed yet"]})
    return out


def _exposure(ev: WatchEvent, it: dict[str, Any]) -> str | None:
    if ev.location in it.get("route", []):
        return "route"
    if ev.category == "factory_fire" and it.get("plant_city") == ev.location:
        return "plant"
    return None


class GlobalWatchAgent(BaseAgent):
    code, name, version = "A6", "global_watch", "1.0.0"

    def _classified(self, text: str, locs: list[dict[str, Any]], run_id: str | None) -> list[tuple[dict[str, Any], str, str]]:
        """(place, category, status) per exposure (A6-06). The model path names one place; the rubric runs per place kind."""
        best = next((p for p in locs if p["kind"] == "chokepoint"), locs[0])
        got = llm_classify(text, best, run_id)
        if got is not None:
            self._llm_results.append(got[3])
            self._llm_checked += 1
        if got is not None and got[0] != "_unverified" and got[2] is not None:
            self._llm_used += 1
            return [(got[2], got[0], got[1])]
        return [(loc, *classify(text, loc["kind"])) for loc in locs]

    def process(self, articles: list[dict[str, Any]], items: list[dict[str, Any]], window_hours: int | None = None,
                run_id: str | None = None) -> list[WatchEvent]:
        """articles: {url,title,description,published_at,source}; items: {code, route:[place names], plant_city, package}."""
        window = int(window_hours if window_hours is not None else _WATCH["corroboration"].get("window_hours", 24))
        self._llm_results: list[LLMResult] = []
        self._llm_checked, self._llm_used = 0, 0
        self.unmapped: list[dict[str, Any]] = []
        groups: dict[tuple[Any, ...], WatchEvent] = {}
        seen_urls: set[str] = set()
        for a in sorted(articles, key=lambda x: (x.get("published_at") or "", x.get("url", ""))):
            h = hashlib.sha256(a["url"].encode()).hexdigest()
            if h in seen_urls:
                continue
            seen_urls.add(h)
            self._ingest_article(a, groups, window, run_id)
        return _finalize_events(groups, items)

    def _ingest_article(self, a: dict[str, Any], groups: dict[tuple[Any, ...], WatchEvent], window: int, run_id: str | None) -> None:
        text = f"{a['title']}. {a.get('description', '')}"
        locs, ambiguous = match_locations(text)
        self.unmapped += [{"place": n, "reason": "ambiguous_place", "url": a["url"], "title": a["title"]} for n in ambiguous]
        if not locs:
            return
        ts = a.get("published_at") or datetime.now(timezone.utc).isoformat()
        src = {
            "url": a["url"],
            "title": a["title"],
            "source": a.get("source"),
            "published_at": ts,
            "domain": registrable_domain(a["url"], a.get("source")),
            "quote": a["title"],
        }
        for loc, cat, status in self._classified(text, locs, run_id):
            for ev in _event_targets(groups, loc, cat, status, a, ts, window):
                dup = any(s["domain"] != src["domain"] and near_duplicate(a["title"], s["title"]) for s in ev.sources)
                ev.sources.append(dict(src, syndicated=dup))
                ev.advance(status, ts)

    def run(self, articles: list[dict[str, Any]], items: list[dict[str, Any]], delay_caused: dict[str, Any] | None = None) -> Envelope:
        """delay_caused: optional {item code: A7 delay in days}, used in the "why" chain (A6-07)."""
        t0 = time.perf_counter()
        book = SourceBook()
        run_id = self.new_run_id()
        events = self.process(articles, items, run_id=run_id)
        out = [_event_row(e, book, items, delay_caused) for e in events]
        top = out[0] if out else None
        summary = f"{len(out)} event(s); highest severity {top['severity_final']} at {top['location']}." if top else "No relevant events."
        meta, conf = self._run_meta(t0)
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=run_id,
            subject={"type": "watch", "id": "routes", "code": "routes"},
            status="ok",
            summary=summary,
            result={"events": out, "world_version": world_version(out), "unmapped": self.unmapped},
            confidence=conf,
            confidence_band=band(conf),
            sources=book.items,
            run_meta=meta,
        )

    def _run_meta(self, t0: float) -> tuple[RunMeta, float]:
        meta, conf = RunMeta(latency_ms=int((time.perf_counter() - t0) * 1000)), 0.75
        if not self._llm_results:
            return meta, conf
        from app.llm.router import merge_meta
        from app.trust.confidence import raw_confidence

        meta = RunMeta(**{**merge_meta(self._llm_results, meta.model_dump()), "latency_ms": meta.latency_ms})
        conf = min(conf, round(raw_confidence(citations=self._llm_used / max(1, self._llm_checked), method="llm"), 2))
        return meta, conf


def _event_targets(groups: dict[tuple[Any, ...], WatchEvent], loc: dict[str, Any], cat: str, status: str, a: dict[str, Any],
                   ts: str, window: int) -> list[WatchEvent]:
    """The events one classified report attaches to (creating the group when new)."""
    if cat == "irrelevant":  # "X reopened, back to normal": closes whatever is open at X
        if status != "resolved":
            return []
        return [g for (code, _), g in groups.items() if code == loc["code"]]
    sev, lo, hi = RUBRIC[cat]
    if a.get("forecast_severity"):
        sev = a["forecast_severity"]
    ev = groups.get((loc["code"], cat))
    if ev is None:
        ev = WatchEvent(f"{loc['code']}-{cat}-{ts[:10]}", loc["code"], loc["name"], cat, sev, sev, status, lo, hi, ts,
                        last_seen=ts, window_hours=window)
        groups[(loc["code"], cat)] = ev
    return [ev]


def _finalize_events(groups: dict[tuple[Any, ...], WatchEvent], items: list[dict[str, Any]]) -> list[WatchEvent]:
    out = []
    for ev in groups.values():
        n = ev.sources_count
        ev.severity_final = ev.severity_raw if n >= ALERT_MIN_INDEPENDENT_SOURCES else min(ev.severity_raw, SINGLE_SOURCE_CAP)
        if ev.status != "resolved" and n >= ALERT_MIN_INDEPENDENT_SOURCES:
            ev.status = "confirmed"
        ev.exposures = {it["code"]: x for it in items if (x := _exposure(ev, it))}
        ev.affected_items = list(ev.exposures)
        ev.alert_channels = [] if ev.status == "resolved" else route_channels(ev.severity_final)
        out.append(ev)
    return sorted(out, key=lambda e: -e.severity_final)


def _event_message(e: WatchEvent) -> str:
    return (
        f"Severity {e.severity_final}: {e.sources[0]['title']} ({e.sources_count} source{'s' if e.sources_count != 1 else ''}). "
        + (f"Affects {', '.join(e.affected_items)}. " if e.affected_items else "")
        + f"Expected extra {e.delay_low}-{e.delay_high} days."
    )


def _event_row(e: WatchEvent, book: SourceBook, items: list[dict[str, Any]], delay_caused: dict[str, Any] | None) -> dict[str, Any]:
    sids = [
        book.add({"type": "web", "url": s["url"], "description": s["title"], "published_at": s["published_at"], "publisher": s["source"]})
        for s in e.sources
    ]
    return {
        "group_id": e.group_id,
        "location": e.location,
        "location_code": e.location_code,
        "category": e.category,
        "severity_raw": e.severity_raw,
        "severity_final": e.severity_final,
        "capped_single_source": e.severity_final < e.severity_raw,
        "status": e.status,
        "expected_delay_days_low": e.delay_low,
        "expected_delay_days_high": e.delay_high,
        "sources_count": e.sources_count,
        "source_ids": sids,
        "affected_items": e.affected_items,
        "alert_channels": e.alert_channels,
        "message": _event_message(e),
        "first_seen": e.first_seen,
        "last_seen": e.last_seen,
        "lifecycle": e.lifecycle,
        "lifecycle_history": e.lifecycle_history,
        "syndicated_sources": e.syndicated_count,
        "window_hours": e.window_hours,
        "why": why_chain(e, items, delay_caused),
    }


def a7_world_chain(events: list[dict[str, Any]], expected_delay_days: float | None) -> tuple[str, list[dict[str, Any]]]:
    """A6-07 for an A7 run: the world version of the active watch events it used (`active_events_for` rows) and,
    per event, event -> route / plant -> days at risk -> the A7 expected delay."""
    rows = sorted(
        json.dumps({k: e.get(k) for k in ("id", "status", "category", "location", "kind", "delay_low", "delay_high")}, sort_keys=True, default=str)
        for e in events
    )
    wv = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
    chain = [
        {
            "event": e.get("id"),
            "exposure": e.get("kind"),
            "place": e.get("location"),
            "days_at_risk": {"low": e.get("delay_low"), "high": e.get("delay_high")},
            "a7_expected_delay_days": expected_delay_days,
        }
        for e in events
    ]
    return wv, chain
