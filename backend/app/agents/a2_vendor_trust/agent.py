"""A2 Vendor Trust (spec section 9, A2).

identity (bid form + documents, every field with a quote) -> checks through a
RegistryProvider -> checks_completed_pct -> BR-10 label -> ML score (ranking
only, gated) -> next steps with email drafts. A check with no source is
`not_checked`, never `pass` (AC-A2.2). The word for deliberate deception is
never emitted (BR-11 / AC-07.1)."""
from __future__ import annotations
from typing import Any

import json
import re
import statistics
import time
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz

from app.agents.a2_vendor_trust import trust as tr
from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.config import REPO_ROOT
from app.ml.train import load_model  # noqa: F401
from app.parsing.pdf import ParsedDocument, note_unreadable
from app.rules.vendor_rules import HARD, OUTPUT_CODE, REASON_TEXT, vendor_label
from app.trust.citations import source_for_line

_GSTIN = re.compile(r"\bGSTIN\s*[:\-]?\s*([0-9A-Z]{15})\b")
_CIN = re.compile(r"\bCIN\s*[:\-]?\s*([LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})\b")
_EMAIL = re.compile(r"\b[\w.+-]+@([\w-]+\.[\w.-]+)\b")
_FREE_MAIL = {"gmail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "outlook.com", "rediffmail.com", "proton.me", "protonmail.com", "icloud.com"}
_NAME = re.compile(r"^(?:Quotation|Offer|Proposal|Quote|Bid)\s*[-–:]\s*(.+)$", re.I)

CHECK_TYPES = ["tax_registration", "company_registration", "debarment", "court_cases", "certificates", "bank_name_match",
               "domain_age", "email_domain", "address", "document_forensics", "price_sanity", "references"]


@dataclass
class Check:
    type: str
    result: str                       # pass | fail | not_found | not_checked | error
    value: dict[str, Any] = field(default_factory=dict)
    evidence: str = ""
    source_name: str | None = None
    source_url: str | None = None
    checked_at: str | None = None
    provider: str = "mock"

    def __post_init__(self) -> None:
        if self.result in ("pass", "fail") and not self.source_name:      # AC-A2.2
            self.result, self.evidence = "not_checked", "no source available"


class RegistryProvider:
    name = "base"

    def lookup(self, identity: dict[str, Any]) -> dict[str, Any] | None:
        raise NotImplementedError

    def debarment(self) -> dict[str, Any]:
        raise NotImplementedError


class MockRegistryProvider(RegistryProvider):
    """Reads data/mock_registry/vendors.json (demo mode)."""
    name = "mock"

    def __init__(self, path: Path | None = None):
        self.data = json.loads((path or REPO_ROOT / "data/mock_registry/vendors.json").read_text())

    def lookup(self, identity: dict[str, Any]) -> dict[str, Any] | None:
        vendors: list[dict[str, Any]] = self.data["vendors"]
        for v in vendors:
            m = v["match"]
            if identity.get("gstin") and m.get("gstin") == identity["gstin"]:
                return v
            if identity.get("legal_name") and fuzz.token_set_ratio(m["name"].lower(), identity["legal_name"].lower()) >= 95:
                return v
        return None

    def debarment(self) -> dict[str, Any]:
        listing: dict[str, Any] = self.data["debarment_list"]
        return listing

    @property
    def snapshot_date(self) -> str:
        return str(self.data.get("snapshot_date", ""))


def extract_identity(docs: list[ParsedDocument], form: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """LLM seam (schema VendorIdentity). Returns (identity, {field: (doc, line)}, conflicts)."""
    ident: dict[str, Any] = {}
    where: dict[str, Any] = {}
    conflicts: list[str] = []
    for d in docs:
        for ln in d.clean_lines():
            for key, rx in (("legal_name", _NAME), ("gstin", _GSTIN), ("cin", _CIN)):
                m = rx.search(ln.text)
                if not m:
                    continue
                val = m.group(1).strip()
                if key in ident and ident[key] != val:
                    conflicts.append(f"{key} differs between documents: '{ident[key]}' vs '{val}'")
                    continue
                ident.setdefault(key, val)
                where.setdefault(key, (d, ln))
            m = _EMAIL.search(ln.text)
            if m and "email" not in ident:
                ident["email"], where["email"] = m.group(0), (d, ln)
    for k, v in (form or {}).items():
        if v in (None, ""):
            continue
        if k in ident and str(ident[k]).lower() != str(v).lower():
            conflicts.append(f"{k} on the bid form ('{v}') differs from the documents ('{ident[k]}')")
        ident.setdefault(k, v)
    return ident, where, conflicts


_LLM_KEYS = {"legal_name": "legal_name", "tax_id": "gstin", "company_reg_no": "cin", "address": "address",
             "bank_account_holder": "bank_account_holder", "website": "website", "email": "email"}


def llm_identity(docs: list[ParsedDocument], vendor: str, run_id: str | None = None) -> tuple[dict[str, Any], dict[str, Any], list[str], list[Any]]:
    """A2 step 1 with the `a2.extract_identity` prompt. Every field must come with a quote that is found on a clean line
    of the cited document and that contains the value; entity fields also pass the no-fabrication guard (12.2).
    Returns (identity, {field: (doc, line)}, warnings, llm_results). Empty when no model is available."""
    from app.llm import router
    from app.trust.fabrication import check_fields
    from app.trust.grounding import locate, page_sources, verified_in
    if not docs or not router.prompt_available("a2.extract_identity"):
        return {}, {}, [], []
    srcs = [s for i, d in enumerate(docs) for s in page_sources(d, prefix=f"D{i}P")]
    res = router.try_complete("a2.extract_identity", {"vendor": vendor}, sources=srcs, run_id=run_id)
    if res is None:
        return {}, {}, [], []
    corpus = "\n".join(s.text for s in srcs)
    ident, where, warns = {}, {}, []
    for f, key in _LLM_KEYS.items():
        q = getattr(res.data, f)
        if not q.value:
            continue
        m = re.match(r"D(\d+)P(\d+)$", q.source_id or "")
        doc = docs[int(m.group(1))] if m and int(m.group(1)) < len(docs) else None
        line = locate(q.quote, doc, int(m.group(2))) if doc is not None and m is not None else None
        if line is None or not verified_in(q.value, q.quote or ""):
            warns.append(f"Identity field '{f}' from the model could not be verified against the documents; not used.")
            continue
        fab = check_fields({"vendor_name" if f == "legal_name" else f: q.value}, corpus)
        if not fab.ok:
            warns.append(f"Identity field '{f}' blocked by the no-fabrication guard.")
            continue
        val = q.value.strip()
        if key == "gstin" and not re.fullmatch(r"[0-9A-Z]{15}", val):
            key = "tax_id"
        ident[key], where[key] = val, (doc, line)
    return ident, where, warns, [res]


_DRAFT_CACHE: dict[tuple[str, str], dict[str, Any] | None] = {}


def _ai_drafts_on() -> bool:
    """Owner 2026-12-08: onboarding emails use the built-in templates (no AI cost) unless agents.A2.ai_email_drafts is on."""
    from app import runtime_config
    return bool(runtime_config.get(None, "agents.A2.ai_email_drafts"))


def _llm_draft(vendor: str, step: str, ask_for: str, run_id: str | None) -> dict[str, Any] | None:
    """Next-step email draft (temperature 0.3, the user sends). Never sent automatically (BR-61). Off by default; when on,
    each vendor + step is drafted once per process and reused, so re-running the checks costs nothing more."""
    from app.llm import router
    if not _ai_drafts_on() or not router.prompt_available("a2.draft_email"):
        return None
    key = (vendor.strip().lower(), step)
    if key in _DRAFT_CACHE:
        return _DRAFT_CACHE[key]
    _DRAFT_CACHE[key] = out = _llm_draft_call(vendor, step, ask_for, run_id)
    return out


def _llm_draft_call(vendor: str, step: str, ask_for: str, run_id: str | None) -> dict[str, Any] | None:
    from app.llm import router
    res = router.try_complete("a2.draft_email", {"vendor": vendor, "step": step, "ask_for": ask_for}, run_id=run_id)
    if res is None or "fraud" in (res.data.subject + res.data.body).lower():           # AC-07.1
        return None
    from app.trust.grounding import gate_prose
    from app.trust.output_guard import check_answer
    text = f"{res.data.subject}. {res.data.body}"
    if check_answer(text):                          # Ask-01 output checks: approval wording, bypass, role change
        return None
    gate = gate_prose(text, [vendor, step, ask_for], "", purpose="a2.draft_email", run_id=run_id)   # X-02: no new facts
    if gate.dropped:
        return None
    return {"draft": {"subject": res.data.subject, "body": res.data.body}, "res": res}


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return fuzz.token_set_ratio(str(a).lower(), str(b).lower()) >= 95


def pdf_edited_after_signing(meta: dict[str, Any] | None) -> bool | None:
    if not meta:
        return None
    c, m = meta.get("creationDate") or "", meta.get("modDate") or ""
    if not c or not m:
        return None
    return m[:16] > c[:16] if len(m) >= 16 and len(c) >= 16 else None


def _stamp(c: Check, provider: str) -> Check:
    """A2-04: the provider that ran, never a stale "mock"."""
    return replace(c, provider=provider) if c.provider == "mock" else c


def _tax_check(identity: dict[str, Any], reg: dict[str, Any] | None, live: bool, provider: str, now: str) -> Check:
    e = (reg or {}).get("tax_registration")
    if e:
        return Check("tax_registration", "fail" if e["status"] == "cancelled" else "pass" if e["status"] == "active" else "not_found",
                     {"status": e["status"]}, f"GST status: {e['status']}", e["source"], e.get("url"), now, provider)
    if not identity.get("gstin"):
        return Check("tax_registration", "not_checked", {"status": "not_provided"}, "no GSTIN provided")
    if live:
        return Check("tax_registration", "not_checked", {"status": "not_provided"},
                     f"GST verification needs a licensed provider; none is configured for the {provider} provider")
    return Check("tax_registration", "not_found", {"status": "not_found"}, "GSTIN not found at provider",
                 "GST verification (mock provider)", None, now)


def _company_check(reg: dict[str, Any] | None, now: str) -> Check:
    e = (reg or {}).get("company_registration")
    if not e:
        return Check("company_registration", "not_checked", {"status": "not_provided"}, "no company number provided")
    res = "fail" if e["status"] == "struck_off" else "pass" if e["status"] == "active" else "not_found"
    return Check("company_registration", res, {"status": e["status"], "age_months": e.get("age_months", -1)},
                 f"Company status {e['status']}, registered {e.get('age_months', '?')} months ago", e["source"], e.get("url"), now)


def _court_check(reg: dict[str, Any] | None, now: str) -> Check:
    e = (reg or {}).get("court_cases")
    if not e:
        return Check("court_cases", "not_checked")
    return Check("court_cases", "fail" if e["cheating_cases"] else "pass", {"cases": e["cheating_cases"]},
                 f"{e['cheating_cases']} relevant case(s) on record", e["source"], e.get("url"), now)


def _certificates_check(reg: dict[str, Any] | None, now: str) -> Check:
    certs = (reg or {}).get("certificates")
    if not certs:
        return Check("certificates", "not_checked", {"claimed": 0, "checked": 0, "verified": 0}, "no certificates claimed")
    ok = sum(c["found"] for c in certs)
    return Check("certificates", "pass" if ok == len(certs) else "fail", {"claimed": len(certs), "checked": len(certs), "verified": ok},
                 f"{ok} of {len(certs)} certificates found at issuer", certs[0]["source"], certs[0].get("url"), now)


def _bank_check(reg: dict[str, Any] | None, vendor_name: str, now: str) -> Check:
    letter = (reg or {}).get("bank_letter")
    if not letter:
        return Check("bank_name_match", "not_checked", evidence="no bank letter")
    score = fuzz.token_set_ratio(letter["holder"].lower(), vendor_name.lower())
    return Check("bank_name_match", "pass" if score >= 90 else "fail", {"score": score}, f"bank holder name match {score}%",
                 letter["source"], None, now)


def _domain_check(reg: dict[str, Any] | None, now: str) -> Check:
    e = (reg or {}).get("domain")
    if not e:
        return Check("domain_age", "not_checked", {"age_days": -1})
    return Check("domain_age", "pass" if e["age_days"] >= 180 else "fail", {"age_days": e["age_days"]}, f"domain {e['age_days']} days old",
                 e["source"], e.get("url"), now)


def _email_check(identity: dict[str, Any], reg: dict[str, Any] | None, now: str) -> tuple[Check, str | None]:
    """(check, email type). The bid document's own address wins over the registry's record."""
    if identity.get("email"):
        dom = identity["email"].split("@")[-1].lower()
        email_type = "free_webmail" if dom in _FREE_MAIL else "company"
        return Check("email_domain", "fail" if email_type == "free_webmail" else "pass", {"type": email_type}, dom,
                     "bid document email address", None, now), email_type
    e = (reg or {}).get("email_domain")
    if not e:
        return Check("email_domain", "not_checked"), None
    return Check("email_domain", "fail" if e["type"] == "free_webmail" else "pass", {"type": e["type"]}, e["type"],
                 e["source"], None, now), e["type"]


def _address_check(reg: dict[str, Any] | None, now: str) -> Check:
    e = (reg or {}).get("address")
    if not e or e["type"] == "not_verifiable":
        return Check("address", "not_checked", {"type": "not_verifiable"})
    return Check("address", "fail" if e["type"] == "residential" else "pass", {"type": e["type"]}, f"address land use: {e['type']}",
                 e["source"], e.get("url"), now)


def _forensics_check(pdf_meta: dict[str, Any] | None, now: str) -> Check:
    edited = pdf_edited_after_signing(pdf_meta)
    if edited is None:
        return Check("document_forensics", "not_checked", evidence="no PDF metadata")
    return Check("document_forensics", "fail" if edited else "pass", {"edited": edited},
                 "ModDate after CreationDate" if edited else "not modified", "PDF metadata", None, now)


def _price_check(quoted_total: float | None, peer_totals: list[float] | None, now: str) -> tuple[Check, float]:
    """(check, deviation % from the peer median; 0.0 when there is nothing to compare)."""
    peers = [p for p in (peer_totals or []) if p]
    if not (quoted_total and len(peers) >= 2):
        return Check("price_sanity", "not_checked", evidence="fewer than 2 peer bids"), 0.0
    med = statistics.median(peers)
    dev = round((quoted_total - med) / med * 100, 1)
    return Check("price_sanity", "fail" if dev <= -35 else "pass", {"deviation_pct": dev}, f"{dev:+.1f}% vs peer median",
                 "A3 peer bids (computed)", None, now), dev


def _references_check(reg: dict[str, Any] | None, now: str) -> tuple[Check, int]:
    refs = (reg or {}).get("references_verified", 0)
    return Check("references", "pass" if refs else "not_checked", {"verified": refs}, f"{refs} references confirmed",
                 "user-confirmed references" if refs else None, None, now), refs


def _resolve_identity(docs: list[ParsedDocument], vendor_name: str, form: dict[str, Any], run_id: str,
                      warnings: list[str]) -> tuple[dict[str, Any], dict[str, Any], list[str], list[Any]]:
    """Rule extraction plus the model's verified fields. Returns (identity, where, conflicts, llm_results);
    model warnings and conflicts are appended to `warnings`."""
    identity, where, conflicts = extract_identity(docs, {"legal_name": vendor_name, **form})
    llm_ident, llm_where, llm_warn, llm_results = llm_identity(docs, vendor_name, run_id)
    warnings += llm_warn
    for k, v in llm_ident.items():                     # model values fill gaps; disagreements are conflicts (needs you)
        if k not in identity:
            identity[k], where[k] = v, llm_where[k]
        elif not _same(identity[k], v):
            conflicts.append(f"{k} differs between documents: '{identity[k]}' vs '{v}'")
    warnings += conflicts
    return identity, where, conflicts, llm_results


def _rule_inputs(by: dict[str, Check], pct: int, email_type: str | None, refs: int, dev: float) -> dict[str, Any]:
    cert = by["certificates"].value
    return {
        "gst_status": by["tax_registration"].value.get("status", "not_provided"),
        "company_status": by["company_registration"].value.get("status", "not_provided"),
        "company_age_months": by["company_registration"].value.get("age_months", -1),
        "domain_age_days": by["domain_age"].value.get("age_days", -1),
        "email_domain_type": email_type or "company",
        "address_type": by["address"].value.get("type", "not_verifiable"),
        "references_verified": refs, "checks_completed_pct": pct, "price_deviation_pct": dev,
        "pdf_metadata_edited": int(bool(by["document_forensics"].value.get("edited"))),
        "on_debarment_list": int(by["debarment"].result == "fail"),
        "fraud_court_cases": by["court_cases"].value.get("cases", 0),
        "bank_name_mismatch": int(by["bank_name_match"].result == "fail"),
        "certificates_claimed": cert.get("claimed", 0), "certificates_checked": cert.get("checked", 0),
        "certificates_verified": cert.get("verified", 0),
    }


def _completed_pct(checks: list[Check]) -> int:
    applicable = [c for c in checks if c.type != "references"]
    return round(100 * sum(c.result in ("pass", "fail") for c in applicable) / len(applicable))


_CODE_CHECK = {"DEBARRED": "debarment", "GST_CANCELLED": "tax_registration", "COMPANY_STRUCK_OFF": "company_registration",
               "BANK_NAME_MISMATCH": "bank_name_match", "FRAUD_CASE_ON_RECORD": "court_cases",
               "CERTIFICATE_NOT_FOUND_AT_ISSUER": "certificates",
               "COMPANY_UNDER_12_MONTHS": "company_registration", "DOMAIN_UNDER_180_DAYS": "domain_age", "FREE_WEBMAIL": "email_domain",
               "RESIDENTIAL_ADDRESS": "address", "PDF_EDITED_AFTER_SIGNING": "document_forensics", "PRICE_FAR_BELOW_PEERS": "price_sanity"}


def _check_sources(checks: list[Check], book: SourceBook) -> dict[str, str]:
    out = {}
    for c in checks:
        if c.result in ("pass", "fail", "not_found") and c.source_name:
            out[c.type] = book.add({"type": "registry", "description": c.source_name, "url": c.source_url, "checked_at": c.checked_at})
    return out


def _reasons(codes: list[str], cert_rows: list[dict[str, Any]], id_conflicts: list[dict[str, Any]], id_sources: dict[str, str],
             check_src: dict[str, str], by: dict[str, Check], now: str) -> list[dict[str, Any]]:
    extra_src = {"CERTIFICATE_EXPIRED": [s for c in cert_rows if c["status"] == tr.FAIL for s in c["source_ids"]],
                 "IDENTITY_CONFLICT": [id_sources[k] for k in ("gstin", "pan", "address") if k in id_sources]}
    reasons = []
    for code in codes:
        ct = _CODE_CHECK.get(code)
        text = REASON_TEXT[code] + (": " + "; ".join(c["detail"] for c in id_conflicts) if code == "IDENTITY_CONFLICT" else "")
        reasons.append({"code": OUTPUT_CODE.get(code, code), "text": text, "severity": "hard" if code in HARD else "soft",
                        "source_ids": extra_src[code] if code in extra_src else [check_src[ct]] if ct in check_src else [],
                        "checked_at": by[ct].checked_at if ct else now})
    return reasons


def _ml_score(row: dict[str, Any], warnings: list[str]) -> float | None:
    """Ranking only (gated model); None, with a warning, when the model is unavailable."""
    model, _card = load_model("vendor_risk_rank")
    if model is None:
        warnings.append("Vendor-risk ranking model unavailable or failed its gate; label from rules only.")
        return None
    from app.ml.train import calibrated
    probs = model.predict_proba(pd.DataFrame([row]))[0]
    return round(float(calibrated(model, probs[list(model.classes_).index("HIGH_RISK")])[0]), 3)


_ONBOARDING_STEPS = [("Request GST and company registration certificates", "registration documents"),
                     ("Request a bank letter on bank letterhead", "bank letter"),
                     ("Request two client references for similar supplies", "references"),
                     ("Propose a video call or factory visit", "video call / site visit"),
                     ("Suggest a trial order or a bank guarantee", "trial order / bank guarantee")]


def _next_steps(label: str, vendor_name: str, run_id: str, warnings: list[str], llm_results: list[Any]) -> list[dict[str, Any]]:
    """Unverified vendors get five requests, each with an email draft (the model's if it passes the checks)."""
    if label != "UNVERIFIED":
        return []
    next_steps = []
    for step, subj in _ONBOARDING_STEPS:
        draft = {"subject": f"Request for {subj}: {vendor_name}",
                 "body": f"Dear {vendor_name},\n\nAs part of our standard vendor onboarding, please share {subj} "
                         "at your earliest convenience.\n\nRegards"}
        llm_draft = _llm_draft(vendor_name, step, subj, run_id)
        if llm_draft is not None:                  # E-04: output guard + grounding gate, else the template
            draft, gated = tr.safe_draft(llm_draft["draft"], draft, {"vendor": vendor_name, "step": step, "ask_for": subj})
            if gated:
                warnings.append(f"Model email draft for '{subj}' failed the output checks; template used.")
            llm_results.append(llm_draft["res"])
        next_steps.append({"text": step, "email_draft": draft})
    return next_steps


def _summary_text(label: str, vendor_name: str, pct: int, reasons: list[dict[str, Any]], id_conflicts: list[dict[str, Any]]) -> str:
    if label == "VERIFIED":
        return f"{vendor_name}: Verified ({pct}% of checks completed)."
    if label == "HIGH_RISK":
        return f"{vendor_name}: High risk. {len(reasons)} red flag(s): " + "; ".join(str(r["text"]) for r in reasons[:3]) + "."
    if id_conflicts:
        return f"{vendor_name}: Unverified. Identity conflict: {id_conflicts[0]['detail']}."
    return f"{vendor_name}: Unverified. Only {pct}% of checks could be completed; see next steps."


def _run_meta(llm_results: list[Any], t0: float, ml_score: float | None, book: SourceBook, label: str, pct: int) -> tuple[RunMeta, float]:
    """(run meta, confidence). The LLM path merges cost/tokens and caps confidence per 12.5."""
    meta = RunMeta(models=["vendor_risk_rank@1.0.0"] if ml_score is not None else [],
                   latency_ms=int((time.perf_counter() - t0) * 1000))
    conf = 0.9 if label != "UNVERIFIED" else 0.65
    if llm_results:
        from app.llm.router import merge_meta
        from app.trust.confidence import raw_confidence
        meta = RunMeta(**{**merge_meta(llm_results, meta.model_dump()), "latency_ms": meta.latency_ms})
        ver = [x["verified"] for x in book.items if x.get("type") == "document"]
        conf = min(conf, raw_confidence(citations=sum(ver) / len(ver) if ver else None, method="rules", completeness=pct / 100))
    return meta, conf


def _identity_sources(where: dict[str, Any], identity: dict[str, Any], book: SourceBook) -> dict[str, str]:
    """Identity values are text: the value step checks the value is printed whole-token in the quote (X-01)."""
    return {k: book.add(tr.text_value_source(source_for_line("", d, ln), identity[k])) for k, (d, ln) in where.items()}


def _label_for(row: dict[str, Any], cert_rows: list[dict[str, Any]], id_conflicts: list[dict[str, Any]]) -> tuple[str, list[str]]:
    n_expired = sum(c["status"] == tr.FAIL for c in cert_rows)
    return vendor_label({**row, "certificates_expired": n_expired, "identity_conflicts": len(id_conflicts)})


def _certificate_warnings(cert_rows: list[dict[str, Any]]) -> list[str]:
    return [f"Certificate {c['kind']} {c['number'] or '(no number)'}: {c['reason']}." for c in cert_rows
            if c["status"] in (tr.WARN, tr.NEEDS_REVIEW)]


def _checks_out(checks: list[Check], check_src: dict[str, str]) -> list[dict[str, Any]]:
    return [{"type": c.type, "result": c.result, "value": c.value, "evidence": c.evidence, "source_name": c.source_name,
             "source_url": c.source_url, "checked_at": c.checked_at, "provider": c.provider,
             "source_ids": [check_src[c.type]] if c.type in check_src else []} for c in checks]


def _identity_gstins(docs: list[ParsedDocument], form: dict[str, Any], identity: dict[str, Any]) -> list[str]:
    gstins = [m.group(1) for d in docs for ln in d.clean_lines() for m in _GSTIN.finditer(ln.text)]
    return gstins + [str(v) for v in (form.get("gstin"), identity.get("gstin")) if v]


from app.agents.a2_vendor_trust.scorecard import build_scorecard  # noqa: E402  (no import cycle: scorecard imports nothing from here)


class VendorTrustAgent(BaseAgent):
    code, name, version = "A2", "vendor_trust", "1.0.0"

    def __init__(self, provider: RegistryProvider | None = None):
        if provider is None:
            from app.agents.a2_vendor_trust.providers import make_provider      # REGISTRY_MODE: mock (default) | live
            provider = make_provider()
        self.provider = provider

    def run(self, vendor_name: str, docs: list[ParsedDocument] | None = None, form: dict[str, Any] | None = None,
            quoted_total: float | None = None, peer_totals: list[float] | None = None,
            pdf_meta: dict[str, Any] | None = None, today: date | None = None, delivery_date: date | None = None,
            vendor_history: list[dict[str, Any]] | None = None, a3_results: list[dict[str, Any]] | None = None) -> Envelope:
        t0 = time.perf_counter()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        today = today or datetime.now(timezone.utc).date()
        book = SourceBook()
        warnings: list[str] = []
        docs = docs or []
        unread_rows = note_unreadable(list(docs), warnings)
        form = dict(form or {})
        form_certs = form.pop("certificates", None)
        run_id = self.new_run_id()
        identity, where, conflicts, llm_results = _resolve_identity(docs, vendor_name, form, run_id, warnings)
        id_sources = _identity_sources(where, identity, book)
        id_conflicts = tr.identity_conflicts(identity, _identity_gstins(docs, form, identity))                  # A2-03
        warnings += [c["detail"] for c in id_conflicts]

        reg = self.provider.lookup({**identity, "legal_name": identity.get("legal_name") or vendor_name})
        checks, email_type, dev, refs = self._run_checks(identity, vendor_name, reg, pdf_meta, quoted_total, peer_totals, now)
        by = {c.type: c for c in checks}
        pct = _completed_pct(checks)
        row = _rule_inputs(by, pct, email_type, refs, dev)
        cert_rows = self._certificates(docs, form_certs, today, delivery_date, book)            # A2-01
        warnings += _certificate_warnings(cert_rows)
        label, codes = _label_for(row, cert_rows, id_conflicts)
        check_src = _check_sources(checks, book)
        reasons = _reasons(codes, cert_rows, id_conflicts, id_sources, check_src, by, now)
        ml_score = _ml_score(row, warnings)
        next_steps = _next_steps(label, vendor_name, run_id, warnings, llm_results)
        checks_out = _checks_out(checks, check_src)
        card = tr.trust_card(checks_out, id_conflicts, cert_rows, tr.delivery_row(vendor_history, vendor_name, now), now, ml_score, label)
        result = {"vendor": vendor_name, "label": label, "reasons": reasons, "checks": checks_out, "checks_completed_pct": pct,
                  "ml_risk_score": ml_score, "identity": {k: v for k, v in identity.items()}, "identity_source_ids": id_sources,
                  "next_steps": next_steps,
                  "rule_inputs": {("cheating_court_cases" if k == "fraud_court_cases" else k): v for k, v in row.items()},
                  "registry_snapshot": getattr(self.provider, "snapshot_date", None),
                  "identity_conflicts": id_conflicts, "certificate_validity": cert_rows, "trust_card": card,
                  "provider": (prov := self._provider_info(checks, now, reg)), "unreadable_pages": unread_rows,
                  "collusion_signals": tr.collusion_for_vendor(vendor_name, a3_results), "scorecard": build_scorecard(checks_out, cert_rows, prov)}
        meta, conf = _run_meta(llm_results, t0, ml_score, book, label, pct)
        return Envelope(agent=self.agent_id, agent_version=self.version, run_id=run_id,
                        subject={"type": "vendor", "id": vendor_name, "code": vendor_name},
                        status="needs_human" if label == "UNVERIFIED" or conflicts else "ok",
                        summary=_summary_text(label, vendor_name, pct, reasons, id_conflicts),
                        result=result, confidence=conf, confidence_band=band(conf),
                        handoff_reason="Unverified vendor: next steps need your action." if label == "UNVERIFIED" else (
                            "Identity fields conflict across documents." if conflicts else None),
                        sources=book.items, warnings=warnings, run_meta=meta)

    def _provider_info(self, checks: list[Check], now: str, reg: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"name": self.provider.name, "mode": "live" if self.provider.name != "mock" else "mock", "checked_at": now,
                "safety_record": (reg or {}).get("safety_record"),
                "sources": sorted({c.source_name for c in checks if c.source_name}),
                "snapshot_date": getattr(self.provider, "snapshot_date", None)}

    def _run_checks(self, identity: dict[str, Any], vendor_name: str, reg: dict[str, Any] | None, pdf_meta: dict[str, Any] | None,
                    quoted_total: float | None, peer_totals: list[float] | None,
                    now: str) -> tuple[list[Check], str | None, float, int]:
        """All twelve checks in CHECK_TYPES order. Returns (checks, email type, price deviation %, verified references)."""
        name = self.provider.name
        email, email_type = _email_check(identity, reg, now)
        price, dev = _price_check(quoted_total, peer_totals, now)
        references, refs = _references_check(reg, now)
        raw = [_tax_check(identity, reg, name != "mock", name, now), _company_check(reg, now),
               self._debarment(identity, vendor_name, reg, now),                         # A2-02
               _court_check(reg, now), _certificates_check(reg, now), _bank_check(reg, vendor_name, now), _domain_check(reg, now),
               email, _address_check(reg, now), _forensics_check(pdf_meta, now), price, references]
        return [_stamp(c, name) for c in raw], email_type, dev, refs


    def _debarment(self, identity: dict[str, Any], vendor_name: str, reg: dict[str, Any] | None, now: str) -> Check:
        """A2-02: the provider's list snapshot + this vendor's own live hits (A2-05: from the lookup record, never
        from provider state). No list loaded -> NOT_CHECKED (amber), never "pass"."""
        deb = self.provider.debarment()
        extra = (reg or {}).get("debarment_extra") or {}
        entries = list(deb.get("entries") or [{"name": n} for n in deb.get("names", [])]) + list(extra.get("entries", []))
        own = bool(deb.get("loaded", bool(deb.get("names"))))
        loaded = own or bool(extra.get("sources"))
        source = "; ".join(([deb["source"]] if own else []) + list(extra.get("sources", []))) or None
        m = tr.debarment_match(identity, vendor_name, entries, loaded)
        st = m["status"]
        if st == "LISTED":
            e = m["entry"]
            return Check("debarment", "fail", {"listed": True, "status": st, "matched_on": m["matched_on"], "display": "red"},
                         f"listed as '{e.get('name')}' ({e.get('source') or deb['source']}); matched on {', '.join(m['matched_on'])}",
                         source, deb.get("url"), now)
        if st == "NOT_LISTED":
            return Check("debarment", "pass", {"listed": False, "status": st, "display": "green"}, "not on list", source, deb.get("url"), now)
        if st == "NAME_ONLY":
            return Check("debarment", "not_checked", {"listed": False, "status": st, "matched_on": m["matched_on"], "display": "amber"},
                         f"name matches listed '{m['entry'].get('name')}' but GSTIN/PAN differ or are missing; confirm the entity",
                         source, deb.get("url"), now)
        return Check("debarment", "not_checked", {"listed": False, "status": "NOT_CHECKED", "display": "amber"},
                     "no debarment list loaded", None, None, now)

    @staticmethod
    def _certificates(docs: list[ParsedDocument], form_certs: Any, today: date, delivery_date: date | None, book: SourceBook) -> list[dict[str, Any]]:
        """A2-01: certificate rows with validity status, each cited to its bid line (number value-checked)."""
        rows = tr.certificate_status(tr.parse_certificates(docs) + tr.form_certificates(form_certs), today, delivery_date)
        out = []
        for c in rows:
            sids = []
            if c["line"] is not None:
                src = source_for_line("", c["doc"], c["line"])
                sids = [book.add(tr.text_value_source(src, c["number"]) if c["number"] else src)]
            out.append({k: v for k, v in c.items() if k not in ("doc", "line")} | {"source_ids": sids})
        return out
