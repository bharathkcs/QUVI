"""A2 Step 6 helpers (IMPROVEMENT_PLAN section 4, A2-01..A2-07). Pure functions: no module state, no model.

- certificates: validity dates of ISO / BIS / type-test certificates (A2-01);
- identity_conflicts: two GSTINs, PAN vs GSTIN characters 3-12, GSTIN state code vs address state (A2-03);
- debarment_match: legal name + GSTIN + PAN, never the trade name alone; NOT_CHECKED with no list (A2-02);
- collusion_for_vendor: A3-13 pair signals for one vendor (A2-06);
- trust_card: six rows, each with status + evidence + checked_at (A2-07);
- safe_draft / text_value_source: the email-draft gate and the text-value citation check.
"""
from __future__ import annotations
from typing import Any

import re
from datetime import date

from rapidfuzz import fuzz

from app.trust.text import token_in

PASS, FAIL, WARN, NEEDS_REVIEW, NOT_CHECKED = "PASS", "FAIL", "WARN", "NEEDS_REVIEW", "NOT_CHECKED"
NAME_MATCH = 95                     # same fuzzy threshold as the rest of A2

# ------------------------------------------------------------------ A2-01 certificates
_KIND = [("type_test", re.compile(r"(?i)\btype[\s-]?test")),
         ("bis", re.compile(r"(?i)\bBIS\b|\bCM/L\b|\bIS\s*\d{3,5}\b")),
         ("iso", re.compile(r"(?i)\bISO\s*\d{4,5}"))]
_CERT_WORD = re.compile(r"(?i)\b(certificate|certification|licen[cs]e|report|cert\.?)\b")
_NUMBER = re.compile(r"(?i:\b(?:certificate|licen[cs]e|cert|report|no|number))\.?\s*(?i:no\.?|number)?\s*[:#]?\s*"
                     r"([A-Z]{1,6}[A-Z0-9]*(?:[/\-][A-Z0-9]+)+|[A-Z]{1,6}\d+)\b")
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{4})")
_VALID_TO = re.compile(r"(?i)\b(?:valid\s*(?:until|till|upto|up\s+to|to|through|thru)|expir(?:y|es|ing)(?:\s+(?:date|on))?"
                       r"|validity(?:\s+up\s*to)?)\s*[:\-]?\s*" + _DATE)
_VALID_FROM = re.compile(r"(?i)\b(?:valid\s+from|issued\s+on|issue\s+date|date\s+of\s+issue)\s*[:\-]?\s*" + _DATE)


def parse_date(text: str) -> date | None:
    """ISO, d/m/yyyy (Indian order), '31 March 2027', 'March 2027' (end of month). None when unreadable."""
    s = text.strip().rstrip(".")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s)
        m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", s)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(2)[:3].lower() in _MONTHS:
            return date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
        m = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{4})", s)
        if m and m.group(1)[:3].lower() in _MONTHS:
            mon, yr = _MONTHS[m.group(1)[:3].lower()], int(m.group(2))
            nxt = date(yr + (mon == 12), mon % 12 + 1, 1)
            return date.fromordinal(nxt.toordinal() - 1)
    except ValueError:
        return None
    return None


def _cert_from_text(text: str) -> dict[str, Any] | None:
    kind = next((k for k, rx in _KIND if rx.search(text)), None)
    if kind is None or not _CERT_WORD.search(text):
        return None
    num = _NUMBER.search(text)
    to, frm = _VALID_TO.search(text), _VALID_FROM.search(text)
    return {"kind": kind, "number": num.group(1) if num else None,
            "valid_from": parse_date(frm.group(1)) if frm else None, "valid_to": parse_date(to.group(1)) if to else None}


def parse_certificates(docs: Any) -> list[dict[str, Any]]:
    """One row per certificate line in the bid documents: {kind, number, valid_from, valid_to, doc, line}."""
    out = []
    for d in docs or []:
        for ln in d.clean_lines():
            c = _cert_from_text(ln.text)
            if c:
                out.append({**c, "doc": d, "line": ln})
    return out


def form_certificates(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Certificates given on the bid form: {kind, number, valid_to[, valid_from]} with ISO dates (no document line)."""
    out = []
    for c in items or []:
        vt, vf = c.get("valid_to"), c.get("valid_from")
        out.append({"kind": c.get("kind") or "other", "number": c.get("number"),
                    "valid_from": vf if isinstance(vf, date) or vf is None else parse_date(str(vf)),
                    "valid_to": vt if isinstance(vt, date) or vt is None else parse_date(str(vt)), "doc": None, "line": None})
    return out


def certificate_status(certs: list[dict[str, Any]], today: date, delivery_date: date | None = None) -> list[dict[str, Any]]:
    """Expired -> FAIL; expiring before the delivery date -> WARN; no date -> NEEDS_REVIEW; else PASS."""
    out = []
    for c in certs:
        vt = c.get("valid_to")
        if vt is None:
            status, reason = NEEDS_REVIEW, "no validity date stated; ask for the certificate copy"
        elif vt < today:
            status, reason = FAIL, f"expired on {vt.isoformat()}"
        elif delivery_date is not None and vt < delivery_date:
            status, reason = WARN, f"expires on {vt.isoformat()}, before the delivery date {delivery_date.isoformat()}"
        else:
            status, reason = PASS, f"valid until {vt.isoformat()}"
        out.append({"kind": c["kind"], "number": c.get("number"),
                    "valid_from": c["valid_from"].isoformat() if c.get("valid_from") else None,
                    "valid_to": vt.isoformat() if vt else None, "status": status, "reason": reason,
                    "doc": c.get("doc"), "line": c.get("line")})
    return out


# ------------------------------------------------------------------ A2-03 identity conflicts
GST_STATES = {
    "01": ["Jammu and Kashmir"], "02": ["Himachal Pradesh"], "03": ["Punjab"], "04": ["Chandigarh"], "05": ["Uttarakhand"],
    "06": ["Haryana"], "07": ["Delhi", "New Delhi"], "08": ["Rajasthan"], "09": ["Uttar Pradesh"], "10": ["Bihar"],
    "11": ["Sikkim"], "12": ["Arunachal Pradesh"], "13": ["Nagaland"], "14": ["Manipur"], "15": ["Mizoram"], "16": ["Tripura"],
    "17": ["Meghalaya"], "18": ["Assam"], "19": ["West Bengal"], "20": ["Jharkhand"], "21": ["Odisha", "Orissa"],
    "22": ["Chhattisgarh"], "23": ["Madhya Pradesh"], "24": ["Gujarat"], "26": ["Dadra and Nagar Haveli", "Daman and Diu"],
    "27": ["Maharashtra"], "29": ["Karnataka"], "30": ["Goa"], "31": ["Lakshadweep"], "32": ["Kerala"], "33": ["Tamil Nadu"],
    "34": ["Puducherry", "Pondicherry"], "35": ["Andaman and Nicobar"], "36": ["Telangana"], "37": ["Andhra Pradesh"],
    "38": ["Ladakh"],
}
_PAN = re.compile(r"[A-Z]{5}\d{4}[A-Z]")


def pan_of(gstin: str | None) -> str | None:
    g = (gstin or "").strip().upper()
    return g[2:12] if len(g) == 15 else None


def _states_in(address: str) -> set[str]:
    return {code for code, names in GST_STATES.items() for n in names if token_in(n, address)}


def identity_conflicts(identity: dict[str, Any], gstins: list[str]) -> list[dict[str, Any]]:
    """[{kind, detail}] for the three structural conflicts; any of them forces UNVERIFIED."""
    out: list[dict[str, Any]] = []
    seen = list(dict.fromkeys(g.strip().upper() for g in gstins if g))
    if len(seen) > 1:
        out.append({"kind": "MULTIPLE_GSTIN", "detail": "More than one GSTIN for this vendor: " + ", ".join(seen)})
    gstin = (identity.get("gstin") or (seen[0] if seen else "") or "").strip().upper()
    pan = (identity.get("pan") or "").strip().upper()
    if pan and pan_of(gstin) and pan != pan_of(gstin):
        out.append({"kind": "PAN_GSTIN_MISMATCH",
                    "detail": f"PAN {pan} does not match characters 3-12 of GSTIN {gstin} ({pan_of(gstin)})"})
    addr = identity.get("address") or ""
    if gstin[:2].isdigit() and addr:
        states = _states_in(str(addr))
        if states and gstin[:2] not in states:
            named = ", ".join(GST_STATES[c][0] for c in sorted(states))
            home = GST_STATES.get(gstin[:2], ["an unknown state"])[0]
            out.append({"kind": "STATE_CODE_MISMATCH",
                        "detail": f"GSTIN {gstin} has state code {gstin[:2]} ({home}) but the address is in {named}"})
    return out


# ------------------------------------------------------------------ A2-02 debarment
def debarment_match(identity: dict[str, Any], trade_name: str, entries: list[dict[str, Any]], loaded: bool) -> dict[str, Any]:
    """{status: LISTED | NAME_ONLY | NOT_LISTED | NOT_CHECKED, matched_on, entry}. A name hit counts only when the
    identifiers (GSTIN, PAN) on both sides do not contradict it; a hit on GSTIN or PAN counts on its own."""
    if not loaded:
        return {"status": NOT_CHECKED, "matched_on": [], "entry": None}
    legal = (identity.get("legal_name") or trade_name or "").lower()
    gstin = (identity.get("gstin") or "").strip().upper()
    pan = (identity.get("pan") or pan_of(gstin) or "").strip().upper()
    name_only = None
    for e in entries:
        eg, ep = (e.get("gstin") or "").strip().upper(), (e.get("pan") or "").strip().upper()
        on = [k for k, a, b in (("gstin", eg, gstin), ("pan", ep, pan)) if a and b and a == b]
        name_hit = bool(legal) and fuzz.token_set_ratio((e.get("name") or "").lower(), legal) >= NAME_MATCH
        if on:
            return {"status": "LISTED", "matched_on": on + (["legal_name"] if name_hit else []), "entry": e}
        if not name_hit:
            continue
        has_ids = bool(eg or ep)
        if not has_ids:
            return {"status": "LISTED", "matched_on": ["legal_name"], "entry": e}
        name_only = name_only or e                       # same name, identifiers differ or are missing: needs a person
    if name_only is not None:
        return {"status": "NAME_ONLY", "matched_on": ["legal_name"], "entry": name_only}
    return {"status": "NOT_LISTED", "matched_on": [], "entry": None}


# ------------------------------------------------------------------ A2-06 collusion
def collusion_for_vendor(vendor: str, a3_results: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    for res in a3_results or []:
        for pair in res.get("collusion_signals") or []:
            names = pair.get("vendors") or []
            if vendor not in names or not pair.get("signals"):
                continue
            out.append({"package_code": res.get("package_code"), "with_vendors": [n for n in names if n != vendor],
                        "signals": list(pair["signals"]),
                        "note": "Flag only (A3-13): two or more independent signals agree; never an automatic reject."})
    return out


def latest_a3_results(db: Any, project_id: str) -> list[dict[str, Any]]:
    """The newest A3 result per package in this project (from the stored envelopes)."""
    from sqlalchemy import select

    from app.models import AgentRun
    rows = db.scalars(select(AgentRun).where(AgentRun.project_id == project_id, AgentRun.agent.like("A3%"))
                      .order_by(AgentRun.started_at.desc())).all()
    seen, out = set(), []
    for r in rows:
        if r.subject_key in seen or not r.envelope:
            continue
        seen.add(r.subject_key)
        out.append(r.envelope.get("result") or {})
    return out


# ------------------------------------------------------------------ A2-07 trust card
_CHECK_STATUS = {"pass": PASS, "fail": FAIL, "not_found": NEEDS_REVIEW, "not_checked": NOT_CHECKED, "error": NOT_CHECKED}
_ORDER = [FAIL, NEEDS_REVIEW, WARN]
ROWS = {"identity": ["tax_registration", "company_registration", "domain_age", "email_domain", "address"],
        "legal": ["debarment", "court_cases"], "financial": ["bank_name_match", "price_sanity"],
        "delivery_history": [], "quality": ["references", "document_forensics"], "certificates": ["certificates"]}
SLIP_OK_PCT, SLIP_FAIL_PCT = 10.0, 50.0


def _combine(statuses: list[str]) -> str:
    for s in _ORDER:
        if s in statuses:
            return s
    if not statuses or all(s == NOT_CHECKED for s in statuses):
        return NOT_CHECKED
    return PASS if all(s == PASS for s in statuses) else WARN


def delivery_row(history: list[dict[str, Any]] | None, vendor: str, now: str) -> dict[str, Any]:
    """From the A5 vendor slip (A5-02): log(actual/quoted) over the vendor's past orders."""
    import math

    from app.agents.a5_lead_time.history import MIN_VENDOR_ORDERS, vendor_slip_shift
    s = vendor_slip_shift(history, 0.0, vendor)
    if s["vendor_log_mean"] is None:
        return {"status": NOT_CHECKED, "evidence": f"{s['n']} past order(s) on record; need {MIN_VENDOR_ORDERS} for a delivery history.",
                "checked_at": now, "source_ids": [], "parts": ["a5_vendor_slip"]}
    pct = (math.exp(s["vendor_log_mean"]) - 1) * 100
    status = PASS if pct <= SLIP_OK_PCT else WARN if pct <= SLIP_FAIL_PCT else FAIL
    word = "later" if pct >= 0 else "earlier"
    return {"status": status, "evidence": f"Delivered {abs(pct):.0f}% {word} than quoted on average over {s['n']} past orders (A5 vendor slip).",
            "checked_at": now, "source_ids": [], "parts": ["a5_vendor_slip"]}


def trust_card(checks: list[dict[str, Any]], conflicts: list[dict[str, Any]], cert_rows: list[dict[str, Any]], delivery: dict[str, Any], now: str,
               score: float | None, label: str) -> dict[str, Any]:
    by = {c["type"]: c for c in checks}
    rows = []
    for name, types in ROWS.items():
        if name == "delivery_history":
            rows.append({"row": name, **delivery})
            continue
        parts = [by[t] for t in types if t in by]
        statuses = [_CHECK_STATUS.get(c["result"], NOT_CHECKED) for c in parts]
        evidence = [f"{c['type']}: {c['evidence'] or c['result']}" for c in parts]
        sids = [s for c in parts for s in c.get("source_ids", [])]
        if name == "identity" and conflicts:
            statuses.append(NEEDS_REVIEW)
            evidence += [c["detail"] for c in conflicts]
        if name == "certificates" and cert_rows:
            statuses += [c["status"] for c in cert_rows]
            evidence += [f"{c['kind']} {c['number'] or '(no number)'}: {c['reason']}" for c in cert_rows]
            sids += [s for c in cert_rows for s in c.get("source_ids", [])]
        stamps = [c["checked_at"] for c in parts if c.get("checked_at")]
        rows.append({"row": name, "status": _combine(statuses), "evidence": "; ".join(evidence) or "no check available",
                     "checked_at": max(stamps) if stamps else now, "source_ids": sids, "parts": types})
    return {"label": label, "rows": rows, "score": score, "score_parts": [r["row"] for r in rows],
            "score_note": "Ranking aid only; read it with the six rows above. The label comes from the rules."}


# ------------------------------------------------------------------ email drafts and citations
def safe_draft(draft: dict[str, Any], template: dict[str, Any], facts: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """A model-written draft is kept only if it trips no output-guard check and every sentence is grounded in
    `facts` + the template. Otherwise the template is used. Returns (draft, gated)."""
    from app.trust.grounding import AllowedFacts, gate_prose
    from app.trust.output_guard import check_answer
    subject, body = str(draft.get("subject") or ""), str(draft.get("body") or "")
    if not body.strip() or check_answer(subject + "\n" + body) or "fraud" in (subject + body).lower():
        return template, True
    allowed = AllowedFacts.from_values({**facts, "template_subject": template["subject"], "template_body": template["body"]})
    for text in (subject, body):
        if gate_prose(text, allowed, purpose="a2.draft_email").dropped:
            return template, True
    return {"subject": subject, "body": body}, False


def text_value_source(src: dict[str, Any], value: str) -> dict[str, Any]:
    """X-01 value step for a text value: the value must appear whole-token in the quote."""
    ok = token_in(str(value), src.get("quote") or "")
    out = {**src, "checks": ["quote", "value"], "value_text": str(value) if ok else ""}
    if not ok:
        out.update(verified=False, verify_status="VALUE_NOT_IN_QUOTE")
    return out
