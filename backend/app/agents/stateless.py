"""Every specialist callable on its own (TRACK03 Step 5): no QUVI project, no database, no setup.

The MCP tools in `app.mcp_server` and the REST twins in `app.api.routes_stateless` both call these functions, so they give
the same JSON. Documents come in as `{name, base64}`; `{name, url}` is accepted only with AGENT_URL_FETCH=on (an
outbound fetch, off by default). Inputs are checked like any upload (type sniffing, size, PDF limits) and a bad input
raises ValueError with a plain message. Output envelopes carry model, cost_usd and latency_ms.
"""
from __future__ import annotations

import base64
import binascii
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.agents.a1_intake.files import UploadRejected, check_files
from app.agents.base import Envelope
from app.parsing.pdf import Line, ParsedDocument

MAX_DOCUMENTS = 10
MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
URL_TIMEOUT_S = 30
NOT_READ = "must be PDF or Excel (.xlsx)"


# ---------------------------------------------------------------- documents in
def url_fetch_on() -> bool:
    return os.getenv("AGENT_URL_FETCH", "off").strip().lower() in ("on", "true", "1", "yes")


def _fetch(name: str, url: str) -> bytes:
    """Outbound GET for a `{url}` document: only with AGENT_URL_FETCH=on, https only, through `ssrf.safe_get` (public
    hosts only on every redirect hop, size capped)."""
    from app.security import ssrf
    if not url_fetch_on():
        raise ValueError(f"document '{name}': url documents are off (an outbound fetch); send base64, or set AGENT_URL_FETCH=on")
    if urlparse(url).scheme != "https":
        raise ValueError(f"document '{name}': only https URLs are fetched")
    import httpx
    try:
        r = ssrf.safe_get(url, allowed_hosts=None, timeout=URL_TIMEOUT_S, max_bytes=MAX_DOCUMENT_BYTES, redirect_any_public=True)
        r.raise_for_status()
    except ValueError as e:                          # BlockedURL / ResponseTooLarge: say why, plainly
        raise ValueError(f"document '{name}': {e}") from e
    except httpx.HTTPError as e:
        raise ValueError(f"document '{name}': could not be fetched ({type(e).__name__})") from e
    return bytes(r.content)


def document_bytes(doc: dict[str, Any]) -> tuple[str, bytes]:
    name = str(doc.get("name") or "document")[:200]
    if doc.get("base64"):
        try:
            data = base64.b64decode(str(doc["base64"]), validate=True)
        except (binascii.Error, ValueError) as e:
            raise ValueError(f"document '{name}': not valid base64") from e
    elif doc.get("url"):
        data = _fetch(name, str(doc["url"]))
    else:
        raise ValueError(f"document '{name}': give base64 or url")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"document '{name}': larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB")
    return name, data


def parse_upload(name: str, data: bytes, kind: str) -> ParsedDocument:
    """A checked PDF or XLSX upload -> ParsedDocument named as the caller named it (PDF parsed under the time limit)."""
    if kind == "xlsx":
        from app.parsing.xlsx import parse_xlsx
        doc: ParsedDocument = parse_xlsx(data, name)
        return doc
    from app.parsing.pdf import parse_pdf
    from app.security.pdf_limits import run_with_timeout
    fd, tmp = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        doc = run_with_timeout(parse_pdf, tmp)
    finally:
        Path(tmp).unlink(missing_ok=True)
    doc.filename = name
    doc.suspicious = [{**f, "document": name} for f in doc.suspicious]     # findings name the caller's file, not the temp one
    return doc


def parse_document(doc: dict[str, Any]) -> tuple[ParsedDocument, bytes]:
    name, data = document_bytes(doc)
    try:
        safe = check_files([(name, data)])
    except UploadRejected as e:
        raise ValueError(f"document '{name}': {e}") from e
    if len(safe) != 1 or safe[0].kind not in ("pdf", "xlsx"):
        raise ValueError(f"document '{name}' {NOT_READ}")
    try:
        return parse_upload(name, data, safe[0].kind), data
    except (OSError, RuntimeError) as e:
        raise ValueError(f"document '{name}': could not be read ({e})"[:300]) from e


def envelope_out(env: Envelope) -> dict[str, Any]:
    out: dict[str, Any] = env.model_dump(mode="json")
    return out


# ---------------------------------------------------------------- the five tools
def level_bids_from_documents(documents: list[dict[str, Any]], spec: dict[str, Any] | None = None, currency: str = "INR",
                              category: str = "switchgear") -> dict[str, Any]:
    """Bid leveling on 2-10 bid documents (+ optional spec): leveled totals, scope gaps, ranking, every figure sourced."""
    from app.agents.a3_bid_leveling.agent import BidLevelingAgent
    if len(documents) > MAX_DOCUMENTS:
        raise ValueError(f"at most {MAX_DOCUMENTS} documents per call")
    if len(documents) < 2:
        raise ValueError("at least two bid documents are needed to level them")
    bids = [parse_document(d)[0] for d in documents]
    spec_doc = parse_document(spec)[0] if spec else None
    return envelope_out(BidLevelingAgent().run(bids, spec=spec_doc, currency=currency.upper()[:3], category=category))


def check_submittal_from_documents(spec: dict[str, Any], datasheet: dict[str, Any], category: str = "switchgear",
                                   item_code: str | None = None) -> dict[str, Any]:
    """Submittal check: each spec requirement against the vendor datasheet (comply / deviate / missing, with lines)."""
    from app.agents.a4_submittal.agent import SubmittalAgent
    spec_doc = parse_document(spec)[0]
    sub_doc, raw = parse_document(datasheet)
    pdf = raw if raw[:5] == b"%PDF-" else None
    return envelope_out(SubmittalAgent().run(spec_doc, sub_doc, item_code=item_code or "ITEM", category=category,
                                             submittal_pdf=pdf))


def predict_lead_time_for(category: str, rating: str | None = None, region: str | None = None, quantity: int = 1,
                          vendor_quote_weeks: float | None = None) -> dict[str, Any]:
    """Lead time range (P10/P50/P90) around a vendor's quoted weeks; without a quote it says so and gives no number."""
    from app.agents.a5_lead_time.agent import LeadTimeAgent
    if quantity < 1:
        raise ValueError("quantity must be 1 or more")
    env = LeadTimeAgent().run("ITEM", category, rating, vendor_quote_weeks, region, features={"quantity": int(quantity)})
    return envelope_out(env)


def assess_vendor_by_name(name: str, country: str | None = None, registry_ids: dict[str, str] | None = None) -> dict[str, Any]:
    """Vendor trust on a name (+ country, registry ids such as gstin): registry, sanctions and red-flag checks."""
    from app.agents.a2_vendor_trust.agent import VendorTrustAgent
    if not name.strip():
        raise ValueError("a vendor name is needed")
    form = {k: str(v)[:80] for k, v in (registry_ids or {}).items()}
    if country:
        form["country"] = country[:60]
    return envelope_out(VendorTrustAgent().run(name.strip()[:200], form=form))


def discover_vendors(category: str, rating: str | None = None, region: str | None = None,
                     certifications: list[str] | None = None, count: int = 10) -> dict[str, Any]:
    """Vendor discovery: possible suppliers from public sources, each with its link (off unless VENDOR_DISCOVERY=on)."""
    from app.agents.a9_vendor_discovery.agent import VendorDiscoveryAgent
    return envelope_out(VendorDiscoveryAgent().run(category, rating, region, certifications, count))


def _sourced(doc: ParsedDocument, value: Any, line: Line | None) -> dict[str, Any]:
    src = {"document": doc.filename, "page": line.page, "line": line.n, "text": line.text[:300]} if line else None
    return {"value": value, "source": src if value is not None else None}


def extract_bid(document: dict[str, Any]) -> dict[str, Any]:
    """One bid -> supplier, total, currency, delivery, validity, warranty, rating, scope lines; each with page + line."""
    from app.agents.a3_bid_leveling.extract import extract_bid as rules_extract
    doc = parse_document(document)[0]
    vb = rules_extract(doc, None)
    named = vb.name != doc.filename
    supplier_line = next((ln for ln in doc.clean_lines()[:400] if named and vb.name in ln.text), None)
    scope = [{"scope": code, "treatment": e.kind, "amount": e.amount,
              "source": {"document": doc.filename, "page": e.line.page, "line": e.line.n, "text": e.line.text[:300]}}
             for code, evs in vb.scope.items() for e in evs]
    return {
        "document": doc.filename,
        "supplier": _sourced(doc, vb.name if named else None, supplier_line),
        "total": _sourced(doc, vb.quoted_total, vb.total_line),
        "currency": vb.total_currency if vb.quoted_total is not None else None,
        "currency_assumed": bool(vb.currency_assumed or vb.dollar_assumed),
        "delivery_weeks": _sourced(doc, vb.delivery_weeks, vb.delivery_line),
        "delivery_range": list(vb.delivery_range) if vb.delivery_range else None,
        "delivery_multiple": vb.delivery_multiple,
        "validity_days": _sourced(doc, vb.validity_days, vb.validity_line),
        "validity_conflict": vb.validity_conflict,
        "warranty_months": _sourced(doc, vb.warranty_months, vb.warranty_line),
        "rating": _sourced(doc, {"value": vb.rating[0], "unit": vb.rating[1]} if vb.rating else None, vb.rating_line),
        "taxes_excluded": _sourced(doc, True if vb.taxes_extra is not None else None, vb.taxes_extra),
        "scope": scope,
        "unreadable_pages": doc.unreadable_pages,
        "garbled_pages": doc.garbled_pages,
    }
