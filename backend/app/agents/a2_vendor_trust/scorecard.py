"""Pre-qualification scorecard (TRACK03 Step 6): Vendor trust's checks grouped into five areas.

Each area is pass / flag / fail / not_checked, with evidence, source, time and a reason. The rules:
- any check that failed means the area fails;
- a record that was not found, or a mix of passed and unchecked parts, means the area is flagged;
- the area passes only when every part was checked and passed;
- when nothing in the area could be checked, it is not_checked and the reason says why (never a guess).

Overall: fail if any area fails; pass only if every area passes; not_checked if no area was checked; otherwise flag.
Confidence is the share of the five areas that were actually checked. Mock data is labelled on the card.
"""
from __future__ import annotations

import re
from typing import Any

AREAS: dict[str, tuple[str, ...]] = {
    "licensing": ("tax_registration", "company_registration"),
    "safety": (),                                   # from safety certificates (ISO 45001 / OHSAS 18001) only
    "financial": ("bank_name_match", "price_sanity"),
    "legal": ("debarment", "court_cases"),
    "references": ("references",),
}
NO_SOURCE = {
    "licensing": "Could not confirm the company's registration or licences. Turn on supplier lookups (web research) or "
                 "ask for the registration certificate.",
    "safety": "No safety record found: no ISO 45001 certificate in the bid, and no workplace-safety (e.g. OSHA) record "
              "was found online.",
    "financial": "No bank letter in the bid, and fewer than two other bids to compare the price with.",
    "legal": "No banned-supplier list or court record could be searched.",
    "references": "No references confirmed yet. Ask the supplier for two recent similar jobs.",
}
_SAFETY_CERT = re.compile(r"45001|OHSAS|18001", re.I)
MOCK_LABEL = "Sample registry data (mock mode): not a real check."
LIVE_LABEL = "Live registry checks, each with its source and time."
_CHECKED = ("pass", "fail", "not_found")


def _status(results: list[str]) -> str:
    done = [r for r in results if r in _CHECKED]
    if not done:
        return "not_checked"
    if "fail" in done:
        return "fail"
    if "not_found" in done or len(done) < len(results):
        return "flag"
    return "pass"


def _area(name: str, checks: list[dict[str, Any]]) -> dict[str, Any]:
    status = _status([str(c.get("result")) for c in checks])
    srcs = [{"name": c["source_name"], "url": c.get("source_url")} for c in checks if c.get("source_name")]
    open_parts = [c["type"].replace("_", " ") for c in checks if c.get("result") not in _CHECKED]
    reason = NO_SOURCE[name] if status == "not_checked" else (
        f"not checked: {', '.join(open_parts)}" if open_parts else "; ".join(str(c.get("evidence") or "") for c in checks))
    times = sorted(str(c["checked_at"]) for c in checks if c.get("checked_at"))
    return {"status": status, "evidence": [f"{c['type'].replace('_', ' ')}: {c.get('evidence') or c.get('result')}" for c in checks],
            "source_url": next((s["url"] for s in srcs if s["url"]), None), "sources": srcs,
            "checked_at": times[-1] if times else None, "reason": reason, "checks": [c["type"] for c in checks]}


def _safety_record(rec: dict[str, Any], checked_at: str | None) -> dict[str, Any]:
    """The workplace-safety record found by the supplier web research (e.g. OSHA), with its cited page."""
    status = "fail" if rec.get("serious") else "flag" if rec.get("violations") else "pass"
    return {"status": status, "evidence": [rec.get("summary") or f"{rec.get('violations', 0)} violation(s) on record"],
            "source_url": rec.get("url"), "sources": [{"name": rec.get("source"), "url": rec.get("url")}], "checked_at": checked_at,
            "reason": f"{rec.get('violations', 0)} safety violation(s), {rec.get('serious', 0)} serious", "checks": ["safety_record"]}


def _safety(certs: list[dict[str, Any]], checked_at: str | None, record: dict[str, Any] | None = None) -> dict[str, Any]:
    if record and record.get("url"):
        return _safety_record(record, checked_at)
    safe = [c for c in certs if _SAFETY_CERT.search(str(c.get("number") or "")) or _SAFETY_CERT.search(str(c.get("kind") or ""))]
    valid = [c for c in safe if str(c.get("status", "")).upper() == "VALID"]
    if valid:
        c = valid[0]
        return {"status": "pass", "evidence": [f"safety certificate {c.get('number')} valid to {c.get('valid_to')}"],
                "source_url": None, "sources": [{"name": "certificate in the bid documents", "url": None}],
                "checked_at": checked_at, "reason": "valid safety management certificate", "checks": ["certificates"]}
    if safe:
        c = safe[0]
        return {"status": "flag", "evidence": [f"safety certificate {c.get('number')}: {c.get('status')}"], "source_url": None,
                "sources": [{"name": "certificate in the bid documents", "url": None}], "checked_at": checked_at,
                "reason": str(c.get("reason") or "safety certificate is not valid for the order"), "checks": ["certificates"]}
    return {"status": "not_checked", "evidence": [], "source_url": None, "sources": [], "checked_at": None,
            "reason": NO_SOURCE["safety"], "checks": []}


def _overall(areas: dict[str, dict[str, Any]]) -> tuple[str, list[str]]:
    st = {n: a["status"] for n, a in areas.items()}
    reasons = [f"{n}: {areas[n]['reason']}" for n, s in st.items() if s != "pass"]
    if "fail" in st.values():
        return "fail", [r for r in reasons if st[r.split(":")[0]] == "fail"] + [r for r in reasons if st[r.split(":")[0]] != "fail"]
    if all(s == "pass" for s in st.values()):
        return "pass", ["every area checked and passed"]
    if all(s == "not_checked" for s in st.values()):
        return "not_checked", reasons
    return "flag", reasons


def build_scorecard(checks: list[dict[str, Any]], certs: list[dict[str, Any]], provider: dict[str, Any]) -> dict[str, Any]:
    """Scorecard from Vendor trust's `checks` rows, its certificate rows and its provider info."""
    by_type = {c["type"]: c for c in checks}
    checked_at = provider.get("checked_at")
    areas = {n: _area(n, [by_type[t] for t in types if t in by_type]) for n, types in AREAS.items() if n != "safety"}
    for n in AREAS:
        if n != "safety" and not areas[n]["checks"]:
            areas[n] = {**areas[n], "status": "not_checked", "reason": NO_SOURCE[n]}
    areas["safety"] = _safety(certs, checked_at, provider.get("safety_record"))
    areas = {n: areas[n] for n in AREAS}
    overall, reasons = _overall(areas)
    mode = "mock" if provider.get("mode") == "mock" else "live"
    return {"overall": overall, "reasons": reasons,
            "confidence": round(sum(a["status"] != "not_checked" for a in areas.values()) / len(areas), 2),
            "areas": areas, "mode": mode, "label": MOCK_LABEL if mode == "mock" else LIVE_LABEL,
            "provider": provider.get("name"), "checked_at": checked_at}
