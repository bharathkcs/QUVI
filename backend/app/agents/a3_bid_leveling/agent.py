"""A3 Bid Leveling (spec section 9, A3; design section 4, A3).

Parse -> flag suspicious content -> extract price/clauses/terms (`extract.py`, LLM seam in `llm_path.py`) ->
currency (A3-04) -> tax basis to ex-GST (A3-05) -> gap-pricing ladder per scope line (A3-01: vendor adder, peer
median, verified allowance, else not ranked) -> quantity vs RFQ BOQ (A3-06) -> dual totals with a waterfall
(A3-12) -> anomalies (A3-07) -> ranking with the 1% tie band (A3-08) -> X-07 sensitivity -> collusion screen
(A3-13) -> award readiness (A3-14) -> narrative checked by the numeric verifier. Every number is computed by
rules, never by a model; every number shown has a printed quote (X-01) or `computed=True` with its inputs.
"""
from __future__ import annotations
from typing import Any

import re
import time
from dataclasses import dataclass, field

from app.agents.a3_bid_leveling.analysis import (award_readiness, boq_rows, peer_anomalies, recommendation,
                                                 sensitivity_checks, step)
from app.agents.a3_bid_leveling.extract import Evidence, VendorBid, drop_superseded, extract_bid, vendor_name
from app.agents.a3_bid_leveling.ladder import gap_ladder
from app.agents.a3_bid_leveling.llm_path import (_merge_bid, llm_clarification_emails, llm_extract_bid, llm_narrative,
                                                 llm_scope)
from app.agents.a3_bid_leveling.recommend_text import (allowed_numbers, narrative_parts, recommendation_reason,
                                                       watch_items)
from app.agents.a3_bid_leveling.template_scope import add_template_scope
from app.agents.a3_bid_leveling.vendor_helpers import (_base_out, _blocked, _fx_rate, _rfq_items, _treatment, _usable_fx,
                                                       enforce_rank_eligibility, rank_blockers)
from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.config import get_settings, scope_template
from app.parsing.pdf import ParsedDocument, unreadable_report
from app.rules.collusion import collusion_screen
from app.rules.leveling_commercial import DEFAULT_GST_RATE, load_allowances, load_fx_table
from app.rules.leveling_rules import priced_amounts, rank_vendors
from app.trust.citations import computation_source, source_for_line
from app.trust.numbers import fmt_inr, verify_numbers

__all__ = ["BidLevelingAgent", "Evidence", "VendorBid", "extract_bid", "vendor_name", "_merge_bid", "_usable_fx", "_blocked",
           "rank_blockers", "enforce_rank_eligibility"]

ABNORMALLY_LOW_RATIO = 0.33          # a whole bid below 0.33x the median of the others: possible missing scope


@dataclass
class _RunState:
    """Everything one `run` shares between its stages."""
    t0: float
    settings: Any
    book: SourceBook
    warnings: list[str]
    run_id: str
    package_code: str | None
    currency: str
    trust_labels: dict[str, str]
    technical_gaps: set[str]
    vbs: list[VendorBid]
    suspicious: list[dict[str, Any]]
    llm_on: bool
    llm_results: list[Any]
    agreements: list[float]
    params: dict[str, Any]
    critical_path: bool
    float_weeks: float | None
    award_history: list[dict[str, Any]] | None
    spec: ParsedDocument | None
    vendors_out: list[dict[str, Any]] = field(default_factory=list)
    clar: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    sens_ctx: list[dict[str, Any]] = field(default_factory=list)
    unreadable: list[dict[str, Any]] = field(default_factory=list)


def _spec_warranty(spec: ParsedDocument | None) -> float | None:
    """Minimum warranty (months) the spec asks for; the last matching line wins."""
    if spec is None:
        return None
    spec_warranty = None
    for ln in spec.clean_lines():
        m = re.search(r"warranty[^.\d]*(?:minimum|at least)\s*(\d+)\s*(years?|months?)", ln.text, re.I)
        if m:
            spec_warranty = float(m.group(1)) * (12 if m.group(2).lower().startswith("year") else 1)
    return spec_warranty


def _collect_suspicious(vbs: list[VendorBid], warnings: list[str]) -> list[dict[str, Any]]:
    suspicious: list[dict[str, Any]] = []
    for vb in vbs:
        for sp in vb.doc.suspicious:
            suspicious.append({k: sp[k] for k in ("document", "page")} | {"text": sp["text"], "action": "ignored"})
            warnings.append(f"{sp['document']} page {sp['page']} contains text addressed to AI/reviewers or hidden text; ignored.")
    return suspicious


def _llm_extract_all(spec: ParsedDocument | None, tpl: list[dict[str, Any]], vbs: list[VendorBid], run_id: str,
                     warnings: list[str]) -> tuple[list[dict[str, Any]], list[Any], list[float]]:
    """LLM path (spec 9 A3 steps 2-3); rules fill anything not verified. Replaces entries of `vbs` in place."""
    llm_results: list[Any] = []
    agreements: list[float] = []
    if spec is not None:
        tpl, r = llm_scope(spec, tpl, run_id)
        llm_results += r
    scope_in = [{"code": l["code"], "description": l["description"]} for l in tpl if l["code"] != "main_equipment"]
    for i, det in enumerate(vbs):
        lvb, res, w, agree = llm_extract_bid(det.doc, scope_in, run_id)
        llm_results += res
        warnings += w
        if lvb is None:
            continue
        agreements.append(agree if agree is not None else 0.0)
        vbs[i] = _merge_bid(lvb, det, warnings)
    return tpl, llm_results, agreements


def currency_unconfirmed(vb: VendorBid, currency: str, confirmed: set[str]) -> bool:
    """The bid's currency is a guess the buyer has not confirmed: bare amounts read as INR, or '$' read as USD in a
    project priced in another currency (a '$' may be CAD, AUD, SGD ...). '$' in a USD project only gets a review note."""
    guessed = vb.currency_assumed or (vb.dollar_assumed and currency.upper() != "USD")
    return guessed and vb.name not in confirmed


def _peer_prices(vbs: list[VendorBid], scope_codes: list[str], treat: dict[str, Any], currency: str, fx: dict[str, dict[str, Any]],
                 confirmed: set[str]) -> dict[str, dict[str, float | None]]:
    peer_prices: dict[str, dict[str, float | None]] = {c: {} for c in scope_codes}
    for vb in vbs:  # peer prices per scope line in the comparison currency (BR-20)
        # an assumed (unconfirmed) or unconvertible currency never prices another vendor's gap
        rate = None if currency_unconfirmed(vb, currency, confirmed) else _fx_rate(vb, currency, fx)[0]
        for c in scope_codes:
            amt = treat[vb.name][c][1]
            peer_prices[c][vb.name] = amt * rate if amt is not None and rate is not None else None
    return peer_prices


def _build_params(vbs: list[VendorBid], tpl: list[dict[str, Any]], spec: ParsedDocument | None, boq: list[dict[str, Any]] | None,
                  fx_rates: dict[str, dict[str, Any]] | None, allowances: dict[str, dict[str, Any]] | None, category: str,
                  currency: str, trust_labels: dict[str, str], confirmed_vendors: set[str] | None, spec_warranty: float | None,
                  short_days: Any) -> dict[str, Any]:
    scope_codes = [l["code"] for l in tpl if l["code"] != "main_equipment"]
    scope_desc = {l["code"]: l["description"] for l in tpl}
    fx = load_fx_table() if fx_rates is None else {k.upper(): v for k, v in fx_rates.items()}
    allow = load_allowances(category) if allowances is None else allowances
    treat = {vb.name: {c: _treatment(vb.scope.get(c, [])) for c in scope_codes} for vb in vbs}
    confirmed = set(confirmed_vendors or ())
    return {
        "confirmed_currency": confirmed,
        "trust": trust_labels,
        "currency": currency,
        "fx": fx,
        "allow": allow,
        "treat": treat,
        "peer_prices": _peer_prices(vbs, scope_codes, treat, currency, fx, confirmed),
        "scope_codes": scope_codes,
        "scope_desc": scope_desc,
        "rfq": _rfq_items(spec, boq),
        "spec_warranty": spec_warranty,
        "short_days": short_days,
        "any_tax_stated": any(vb.tax_basis != "unknown" for vb in vbs),
    }


def _ranking_input(vendors_out: list[dict[str, Any]], trust_labels: dict[str, str], technical_gaps: set[str], currency: str,
                   confirmed: set[str]) -> list[dict[str, Any]]:
    return [
        {
            "name": v["vendor"],
            "leveled_total": v["leveled_total"],
            "delivery_weeks": v["delivery_weeks"],
            "validity_days": v["validity_days"],
            "eligible": v["trust_label"] != "HIGH_RISK"
            and v["vendor"] not in technical_gaps
            and not v.get("unpriced_scope")
            and v.get("leveled_total") is not None
            and not v["block_reasons"]
            and not rank_blockers(v, currency, confirmed),
        }
        for v in vendors_out
        if v["status"] == "comparable"
    ]


def _gap_steps(base: float, adders: list[dict[str, Any]], adjustments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Waterfall steps for the gap plugs (A3-01) and the quantity normalisations (A3-06)."""
    steps: list[dict[str, Any]] = []
    running: float | None = base
    for a in adders:
        running = running + a["amount"] if a["amount"] is not None and running is not None else None
        steps.append(
            step(
                "gap_plug",
                f"{a['scope']} ({a['basis'].replace('_', ' ')})",
                a["amount"],
                running,
                computed=a["basis"] != "vendor_stated",
                source_ids=a["source_ids"],
                scope=a["scope"],
                basis=a["basis"],
            )
        )
    for adj in adjustments:
        running = running + adj["amount"] if running is not None else None
        steps.append(
            step(
                "qty",
                f"Quantity normalised to the RFQ: {adj['scope']}",
                adj["amount"],
                running,
                computed=True,
                source_ids=adj["source_ids"],
                scope=adj["scope"],
            )
        )
    return steps


def _sens_entry(vb: VendorBid, base: float, known: float, adders: list[dict[str, Any]], gaps: list[dict[str, Any]]) -> dict[str, Any]:
    """The per-vendor input of the X-07 sensitivity checks."""
    return {
        "name": vb.name,
        "gaps": [a["scope"] for a in gaps],
        "lower": known,
        "upper": (known + sum(a["high"] for a in gaps)) if gaps and all(a.get("high") is not None for a in gaps) else None,
        "plugs": [
            {"scope": a["scope"], "amount": a["amount"], "low": a.get("low"), "high": a.get("high")}
            for a in adders
            if a["basis"] in ("peer_median", "allowance")
        ],
        "tax_unknown": vb.tax_basis == "unknown",
        "tax_base": base,
        "tax_rate": DEFAULT_GST_RATE,
    }


def _base_confidence(book: SourceBook, clar: list[str]) -> tuple[float, float]:
    """(fraction of verified document sources, rules-only confidence)."""
    verified = [x for x in book.items if x.get("type") == "document"]
    frac = sum(x["verified"] for x in verified) / len(verified) if verified else 0.0
    return frac, round(0.5 + 0.4 * frac - (0.1 if clar else 0.0), 2)


class BidLevelingAgent(BaseAgent):
    code, name, version = "A3", "bid_leveling", "1.1.0"

    # ------------------------------------------------------------------ per-vendor leveling
    def _ladder(
        self,
        vb: VendorBid,
        c: Any,
        tr: Any,
        amt: Any,
        ev: Evidence | None,
        peers_inr: Any,
        rate: Any,
        allow: Any,
        desc: Any,
        book: SourceBook,
        clar: list[str],
    ) -> dict[str, Any] | None:
        """Gap-pricing ladder for one scope line (A3-01): vendor adder -> peer median -> verified allowance -> unpriced."""
        return gap_ladder(vb, c, tr, amt, ev, peers_inr, rate, allow, desc, book, clar)

    def _conditions(self, vb: VendorBid, book: SourceBook, spec_warranty: Any, short_days: Any) -> list[dict[str, Any]]:
        conds = []
        if vb.validity_days is not None and vb.validity_line is not None:  # extract sets both together
            sid = book.add(source_for_line("", vb.doc, vb.validity_line))
            conds.append(
                {
                    "category": "validity",
                    "text": f"validity {vb.validity_days} days" + (" (short)" if vb.validity_days < short_days else ""),
                    "source_ids": [sid],
                }
            )
        if vb.warranty_months is not None and vb.warranty_line is not None:  # extract sets both together
            sid = book.add(source_for_line("", vb.doc, vb.warranty_line))
            below = spec_warranty is not None and vb.warranty_months < spec_warranty
            conds.append(
                {
                    "category": "warranty",
                    "text": f"warranty {vb.warranty_months:g} months" + (f", below {spec_warranty / 12:g}-year spec" if below else ""),
                    "source_ids": [sid],
                }
            )
        for c in vb.conditions:
            conds.append({"category": c["category"], "text": c["text"], "source_ids": [book.add(source_for_line("", vb.doc, c["line"]))]})
        if vb.taxes_extra is not None:
            conds.append(
                {
                    "category": "taxes",
                    "text": "taxes extra; compared separately (BR-22)",
                    "source_ids": [book.add(source_for_line("", vb.doc, vb.taxes_extra))],
                }
            )
        return conds

    def _tax_step(self, vb: VendorBid, base: float, book: SourceBook, total_sid: Any) -> tuple[float, dict[str, Any] | None]:
        if vb.tax_basis != "incl_gst":
            return base, None
        r = vb.tax_rate or DEFAULT_GST_RATE
        ex = base / (1 + r)
        sid = book.add(
            computation_source(
                f"GST removed: printed total includes GST at {r * 100:g}%; ex-GST = total / {1 + r:g}",
                [
                    {"amount": base, "gst_rate": r, "source_id": total_sid},
                    {"tax_line_source_id": book.add(source_for_line("", vb.doc, vb.tax_line)) if vb.tax_line else None},
                ],
            )
        )
        return ex, step("tax", f"GST removed (price included GST at {r * 100:g}%)", ex - base, ex, computed=True, source_ids=[sid])

    def _currency_blocked(self, vb: VendorBid, out: dict[str, Any], currency: str, problem: str, warnings: list[str],
                          clar: list[str]) -> dict[str, Any]:
        """A vendor whose prices cannot be converted to the comparison currency: shown with the reason, never ranked."""
        warnings.append(
            f"{vb.doc.filename}: {problem}; cannot be compared with {currency} bids (CURRENCY_MISMATCH). "
            f"Ask the vendor to re-quote in {currency}."
        )
        clar.append(f"{vb.name}: please re-quote in {currency} (your offer {problem}).")
        out.update({"status": "not_comparable", "block_reasons": ["CURRENCY_MISMATCH"]})
        return out

    def _price_steps(self, vb: VendorBid, out: dict[str, Any], p: dict[str, Any], q: float, rate: float,
                     fxrec: dict[str, Any] | None, total_sid: Any, book: SourceBook) -> tuple[float, list[dict[str, Any]]]:
        """Waterfall head: quoted total, FX conversion, GST removal. Returns (ex-GST base in comparison currency, steps)."""
        wf = [
            step(
                "quoted_total",
                "Quoted total as printed",
                q,
                q,
                source_ids=[total_sid] if total_sid else [],
                currency=vb.total_currency,
                computed=vb.total_computed,
            )
        ]
        base = q * rate
        if fxrec:
            sid = book.add(
                computation_source(
                    f"converted at {fxrec['rate']:g} {p['currency']} per {fxrec['currency']} (as of {fxrec['as_of']})",
                    [{"amount": q, **fxrec, "source_id": total_sid}],
                )
            )
            wf.append(
                step(
                    "fx",
                    f"Converted to {p['currency']} at {fxrec['rate']:g} per {fxrec['currency']} (as of {fxrec['as_of']})",
                    base - q,
                    base,
                    computed=True,
                    source_ids=[sid],
                )
            )
            out["fx"] = fxrec
        base, tax = self._tax_step(vb, base, book, total_sid)
        if tax:
            wf.append(tax)
        return base, wf

    def _scope_adders(self, vb: VendorBid, p: dict[str, Any], rate: float, book: SourceBook,
                      clar: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Per scope line: the treatment record and the gap-pricing adder (if any). Returns (lines, adders)."""
        lines: list[dict[str, Any]] = []
        adders: list[dict[str, Any]] = []
        for c in p["scope_codes"]:
            tr, amt, ev = p["treat"][vb.name][c]
            line_sid = book.add(source_for_line("", vb.doc, ev.line, value=amt)) if ev else None
            lines.append({"scope": p["scope_desc"][c], "treatment": tr, "quoted_amount": amt, "source_ids": [line_sid] if line_sid else []})
            peers = {n: v for n, v in p["peer_prices"][c].items() if n != vb.name}
            a = self._ladder(vb, c, tr, amt, ev, peers, rate, p["allow"], p["scope_desc"][c], book, clar)
            if a:
                adders.append(a)
        return lines, adders

    def _close_level(self, vb: VendorBid, out: dict[str, Any], p: dict[str, Any], wf: list[dict[str, Any]], known: float,
                     gaps: list[dict[str, Any]], warnings: list[str], clar: list[str]) -> dict[str, Any]:
        """Last leveling step: not comparable on an unpriced gap (A3-01) or an unconfirmed assumed currency, else the total."""
        if gaps:  # A3-01 ladder step 4: an unpriced gap => not ranked, so it cannot win
            warnings.append(
                f"{vb.name}: {', '.join(g['scope'] for g in gaps)} has no price (vendor, peers or verified allowance); not ranked until clarified."
            )
            reasons = (["UNPRICED_SCOPE"] if any(g["treatment"] != "not_mentioned" for g in gaps) else []) + ["NOT_COMPARABLE_WITHOUT_CLARIFICATION"]
            wf.append(step("leveled_total", "Leveled total (not comparable until clarified)", None, None))
            out.update({"status": "not_comparable", "block_reasons": reasons, "unpriced_scope": [g["scope"] for g in gaps], "waterfall": wf})
            return out
        if currency_unconfirmed(vb, p["currency"], p["confirmed_currency"]):
            # bare amounts read as INR, or '$' read as USD in a non-USD project: not rankable until confirmed
            what = "'$' was read as US dollars" if vb.dollar_assumed and not vb.currency_assumed else "currency was assumed (no currency printed)"
            warnings.append(f"{vb.name}: {what}; not ranked until the currency is confirmed.")
            clar.append(f"{vb.name}: confirm the currency of your prices before this bid can be ranked.")
            wf.append(step("leveled_total", "Leveled total (not comparable until currency confirmed)", None, None))
            out.update({"status": "not_comparable", "block_reasons": ["CURRENCY_ASSUMED", "NOT_COMPARABLE_WITHOUT_CLARIFICATION"], "waterfall": wf})
            return out
        wf.append(step("leveled_total", "Leveled total", known, known, computed=True))
        out.update({"leveled_total": known, "waterfall": wf})
        return out

    def _level(self, vb: VendorBid, ctx: dict[str, Any], book: SourceBook, clar: list[str], warnings: list[str], out_rows: Any) -> dict[str, Any]:
        """Dual totals + waterfall for one vendor. Returns the vendor dict; fills ctx (sensitivity) and out_rows (BOQ)."""
        p = ctx["params"]
        out = _base_out(vb, p["trust"])
        if vb.delivery_flagged:
            warnings.append(
                f"{vb.name}: stated delivery of {vb.delivery_weeks:g} weeks is outside the plausible range; "
                "shown as stated, flagged for review and given no tie-break advantage."
            )
        rate, fxrec, problem = _fx_rate(vb, p["currency"], p["fx"])
        total_sid = book.add(source_for_line("", vb.doc, vb.total_line, value=vb.quoted_total)) if vb.total_line is not None else None
        out["quoted_source_id"] = total_sid
        self._alternates(vb, out, book)
        if problem:
            return self._currency_blocked(vb, out, p["currency"], problem, warnings, clar)
        if rate is None or vb.quoted_total is None:  # _fx_rate gives a rate whenever it reports no problem; run() skips no-total bids
            raise ValueError(f"{vb.name}: leveling needs a quoted total and an FX rate")
        self._review_total(vb, out, book, total_sid, warnings, clar)
        base, wf = self._price_steps(vb, out, p, vb.quoted_total, rate, fxrec, total_sid, book)
        if vb.tax_basis == "unknown" and p["any_tax_stated"]:
            out["review"].append("TAX_BASIS_UNKNOWN")
            clar.append(f"{vb.name}: please confirm whether your price includes GST.")
        out["conditions"] = self._conditions(vb, book, p["spec_warranty"], p["short_days"])
        lines, adders = self._scope_adders(vb, p, rate, book, clar)
        boq = boq_rows(vb, p["rfq"], book, rate)
        out_rows.extend(boq["rows"])
        out["anomalies"] += boq["anomalies"]
        out["review"] += sorted(boq["review"])
        wf += _gap_steps(base, adders, boq["adjustments"])
        gaps = [a for a in adders if a["amount"] is None]
        known = base + sum(a["amount"] for a in adders if a["amount"] is not None) + sum(x["amount"] for x in boq["adjustments"])
        out.update({"adders": [{k: v for k, v in a.items() if k not in ("low", "high")} for a in adders], "scope_treatment": lines})
        ctx["entry"] = _sens_entry(vb, base, known, adders, gaps)
        return self._close_level(vb, out, p, wf, known, gaps, warnings, clar)

    def _alternates(self, vb: VendorBid, out: dict[str, Any], book: SourceBook) -> None:
        for ln in vb.alternates:
            amts = priced_amounts(ln.text)
            amount, cur = max(amts, key=lambda x: x[0]) if amts else (None, None)
            out["alternates"].append(
                {"text": ln.text, "amount": amount, "currency": cur, "source_ids": [book.add(source_for_line("", vb.doc, ln, value=amount))]}
            )

    def _review_total(self, vb: VendorBid, out: dict[str, Any], book: SourceBook, total_sid: Any, warnings: list[str], clar: list[str]) -> None:
        src = next((s for s in book.items if s["id"] == total_sid), None) if total_sid else None
        if src is not None and src.get("verify_status") == "LOW_OCR":
            out["review"].append("LOW_OCR")
            warnings.append(f"{vb.name}: the total was read by OCR with low confidence; check it against the document.")
        elif src is not None and not src.get("verified"):
            out["review"].append("TOTAL_UNVERIFIED")
        if not vb.total_labelled:
            out["review"].append("TOTAL_NOT_LABELLED")
            warnings.append(
                f"{vb.name}: no line labelled 'total' in {vb.doc.filename}; "
                + ("the sum of the line items was used." if vb.total_computed else "the only / largest amount was used. Confirm the total.")
            )
            clar.append(f"{vb.name}: please state your total bid price on a line labelled 'Total'.")
        if vb.dollar_assumed and not vb.currency_assumed:
            out["review"].append("DOLLAR_READ_AS_USD")
            warnings.append(f"{vb.name}: only '$' is printed in {vb.doc.filename}; read as US dollars. Confirm the currency.")
        if vb.currency_assumed:
            out["review"].append("CURRENCY_ASSUMED")
            warnings.append(f"{vb.name}: no currency is printed with the total in {vb.doc.filename}; INR was assumed. Confirm the currency.")
            clar.append(f"{vb.name}: please state the currency of your total price.")
        if vb.total_mismatch:
            out["review"].append("TOTAL_MISMATCH")
            warnings.append(f"{vb.name}: the printed total differs from the sum of its printed parts by more than 0.5%.")
            clar.append(f"{vb.name}: your total does not equal the sum of your sub-total and other priced lines; please confirm.")
        for d in vb.disagreements:
            out["review"].append("DISAGREEMENT")
            out["disagreements"].append(
                {
                    "field": d["field"],
                    "rules_value": d["rules_value"],
                    "model_value": d["model_value"],
                    "rules_source_id": book.add(source_for_line("", vb.doc, d["rules_line"])) if d.get("rules_line") else None,
                    "model_source_id": book.add(source_for_line("", vb.doc, d["model_line"])) if d.get("model_line") else None,
                }
            )

    # ------------------------------------------------------------------ run
    def run(
        self,
        bids: list[ParsedDocument],
        spec: ParsedDocument | None = None,
        package_code: str | None = None,
        trust_labels: dict[str, str] | None = None,
        category: str = "switchgear",
        technical_gaps: set[str] | None = None,
        currency: str = "INR",
        boq: list[dict[str, Any]] | None = None,
        fx_rates: dict[str, dict[str, Any]] | None = None,
        allowances: dict[str, dict[str, Any]] | None = None,
        award_history: list[dict[str, Any]] | None = None,
        critical_path: bool = False,
        float_weeks: float | None = None,
        confirmed_currency_vendors: set[str] | None = None,
    ) -> Envelope:
        st = self._prepare(bids, spec, package_code, trust_labels or {}, category, technical_gaps or set(), currency, boq,
                           fx_rates, allowances, award_history, critical_path, float_weeks, confirmed_currency_vendors)
        self._level_all(st)
        return self._conclude(st)

    def _prepare(self, bids: list[ParsedDocument], spec: ParsedDocument | None, package_code: str | None,
                 trust_labels: dict[str, str], category: str, technical_gaps: set[str], currency: str,
                 boq: list[dict[str, Any]] | None, fx_rates: dict[str, dict[str, Any]] | None,
                 allowances: dict[str, dict[str, Any]] | None, award_history: list[dict[str, Any]] | None,
                 critical_path: bool, float_weeks: float | None, confirmed_vendors: set[str] | None) -> _RunState:
        """Extract every bid (rules, then the LLM path when a prompt is available) and build the leveling parameters."""
        t0 = time.perf_counter()
        s = get_settings()
        warnings: list[str] = []
        spec_warranty = _spec_warranty(spec)
        run_id = self.new_run_id()
        vbs, revision_notes = drop_superseded([extract_bid(d, spec_warranty) for d in bids])
        warnings += revision_notes
        suspicious = _collect_suspicious(vbs, warnings)
        unread_rows, unread_notes = unreadable_report([*bids, spec])
        warnings += unread_notes
        tpl = scope_template(category)["scope_lines"]
        for vb in vbs:                                  # the category's own scope words, read by rules (works with AI off)
            add_template_scope(vb, tpl, spec_warranty)
        from app.llm import router

        llm_on = router.prompt_available("a3.extract_bid")
        llm_results: list[Any] = []
        agreements: list[float] = []
        if llm_on:
            tpl, llm_results, agreements = _llm_extract_all(spec, tpl, vbs, run_id, warnings)
        params = _build_params(vbs, tpl, spec, boq, fx_rates, allowances, category, currency, trust_labels, confirmed_vendors,
                               spec_warranty, s.short_validity_days)
        return _RunState(t0, s, SourceBook(), warnings, run_id, package_code, currency, trust_labels, technical_gaps, vbs,
                         suspicious, llm_on, llm_results, agreements, params, critical_path, float_weeks, award_history, spec,
                         unreadable=unread_rows)

    def _level_all(self, st: _RunState) -> None:
        for vb in st.vbs:
            if vb.quoted_total is None:
                st.warnings.append(f"No total price found in {vb.doc.filename}; vendor not leveled."
                                   + (" Part of the document could not be read." if vb.doc.unreadable_pages else ""))
                out = _base_out(vb, st.trust_labels)
                out["status"] = "insufficient_data"
                st.vendors_out.append(out)
                continue
            ctx: dict[str, Any] = {"params": st.params}
            out = self._level(vb, ctx, st.book, st.clar, st.warnings, st.rows)
            st.vendors_out.append(out)
            if "entry" in ctx:
                st.sens_ctx.append({**ctx["entry"], "status": out["status"], "leveled": out["leveled_total"]})

    def _conclude(self, st: _RunState) -> Envelope:
        """Cross-vendor checks, ranking, recommendation, sensitivity, collusion, readiness, then the envelope."""
        s = st.settings
        confirmed = st.params["confirmed_currency"]
        self._abnormally_low(st.vendors_out, st.warnings, st.clar)
        enforce_rank_eligibility(st.vendors_out, st.currency, confirmed, st.warnings, st.clar)
        self._cross_vendor(st.vbs, st.vendors_out, st.rows, st.params, st.award_history, st.spec)
        ranking_in = _ranking_input(st.vendors_out, st.trust_labels, st.technical_gaps, st.currency, confirmed)
        if not any(st.trust_labels.values()):
            st.warnings.append("Vendor trust (A2) has not run; all vendors are shown as UNVERIFIED.")
        ranked = rank_vendors(ranking_in, s.tie_band_pct, s.tie_delivery_advantage_weeks, st.critical_path, st.float_weeks)
        rec = self._recommend_stage(st, ranked)
        ranked_totals = {r["name"]: r["leveled_total"] for r in ranked}
        sens = sensitivity_checks(st.sens_ctx, ranked_totals, st.params["any_tax_stated"])
        collusion = self._collusion
        readiness = award_readiness(rec, st.vendors_out, sens, st.clar, collusion, st.trust_labels)
        result: dict[str, Any] = {
            "package_code": st.package_code,
            "currency": st.currency,
            "vendors": st.vendors_out,
            "recommended": rec,
            "clarification_drafts": list(dict.fromkeys(st.clar)),
            "suspicious_content": st.suspicious,
            "unreadable_pages": st.unreadable,
            "sensitivity": sens,
            "collusion_signals": collusion,
            "award_readiness": readiness,
        }
        return self._envelope(st, ranked, rec, readiness, result)

    def _recommend_stage(self, st: _RunState, ranked: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Recommendation + narrative; with the LLM on, the model narrative replaces the computed one if it verifies."""
        if not ranked:
            return None
        rec, narrative, parts = self._recommend(ranked, st.vendors_out, st.trust_labels, st.settings.tie_band_pct, st.warnings)
        if st.llm_on and narrative:  # step 10 with `a3.narrative`; the computed text is the fallback
            facts = parts + [f"Recommendation reason: {rec['reason']}."]
            narrative, nar_result, nar_warning = llm_narrative(facts, narrative, st.run_id)
            st.llm_results += [nar_result] if nar_result else []
            st.warnings += [nar_warning] if nar_warning else []
        rec["narrative"] = narrative
        return rec

    def _envelope(self, st: _RunState, ranked: list[dict[str, Any]], rec: dict[str, Any] | None, readiness: dict[str, Any],
                  result: dict[str, Any]) -> Envelope:
        frac, conf = _base_confidence(st.book, st.clar)
        status = "needs_human"  # the award is always the user's decision
        handoff = "Award decision requires your confirmation."
        if not ranked:
            status, handoff, conf = "insufficient_data", "No eligible bid with a verified total price.", 0.0
        meta = RunMeta(latency_ms=int((time.perf_counter() - st.t0) * 1000))
        if st.llm_on:
            conf, meta = self._llm_finish(st, result, bool(ranked), conf, frac, meta)
        summary = (
            f"Comparison ready. Recommended: {rec['vendor']} at {fmt_inr(rec['leveled_total'])}. Award readiness: {readiness['status']}."
            if rec
            else "No comparison possible."
        )
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=st.run_id,
            subject={"type": "package", "id": st.package_code, "code": st.package_code},
            status=status,
            summary=summary,
            result=result,
            confidence=conf,
            confidence_band=band(conf),
            handoff_reason=handoff,
            sources=st.book.items,
            warnings=st.warnings,
            run_meta=meta,
        )

    def _llm_finish(self, st: _RunState, result: dict[str, Any], has_ranked: bool, conf: float, frac: float,
                    meta: RunMeta) -> tuple[float, RunMeta]:
        """LLM-on tail: clarification emails (step 11, the user sends them), field confidence, confidence cap, run meta."""
        from app.llm import router

        emails, r = llm_clarification_emails(result["clarification_drafts"], st.package_code, st.run_id)  # step 11 (0.3)
        st.llm_results += r
        result["clarification_emails"] = emails
        low = {vb.name: vb.llm_low_confidence for vb in st.vbs if vb.llm_low_confidence}
        for v in st.vendors_out:  # 11.2: disagreeing fields -> 0.5
            if v["vendor"] in low:
                v["field_confidence"] = {f: 0.5 for f in low[v["vendor"]]}
        if st.llm_results and has_ranked:
            from app.trust.confidence import raw_confidence

            raw = raw_confidence(
                agreement=min(st.agreements) if st.agreements else None, citations=frac, method="llm", completeness=1.0 if not st.clar else 0.8
            )
            conf = min(conf, round(raw, 2))
        if st.llm_results:
            meta = RunMeta(**{**router.merge_meta(st.llm_results, meta.model_dump()), "latency_ms": meta.latency_ms})
        return conf, meta

    # ------------------------------------------------------------------ cross-vendor steps
    def _abnormally_low(self, vendors_out: list[dict[str, Any]], warnings: list[str], clar: list[str]) -> None:
        """A whole bid below 0.33x the median of the other bids: possible missing scope, not ranked until clarified."""
        import statistics

        totals = {v["vendor"]: v["leveled_total"] for v in vendors_out if v["leveled_total"] is not None}
        for v in vendors_out:
            if v["status"] != "comparable":
                continue
            others = [t for n, t in totals.items() if n != v["vendor"]]
            if len(others) >= 2 and v["leveled_total"] < ABNORMALLY_LOW_RATIO * statistics.median(others):
                v.update({"status": "not_comparable", "block_reasons": ["ABNORMALLY_LOW_BID", "NOT_COMPARABLE_WITHOUT_CLARIFICATION"]})
                warnings.append(
                    f"{v['vendor']}: leveled total is below a third of the other bids; possible missing scope. Not ranked until clarified."
                )
                clar.append(f"{v['vendor']}: your price is far below the other offers; please confirm your scope of supply and total.")

    def _cross_vendor(
        self,
        vbs: list[VendorBid],
        vendors_out: list[dict[str, Any]],
        rows: list[Any],
        params: dict[str, Any],
        award_history: list[dict[str, Any]] | None,
        spec: ParsedDocument | None,
    ) -> None:
        by_name = {v["vendor"]: v for v in vendors_out}
        scope_amounts: dict[str, dict[str, float]] = {}
        for v in vendors_out:
            for a in v.get("adders", []):
                if a.get("basis") == "vendor_stated" and a.get("amount"):
                    code = next(c for c, d in params["scope_desc"].items() if d == a["scope"])
                    scope_amounts.setdefault(code, {})[v["vendor"]] = a["amount"]
        for vendor, extra in peer_anomalies(rows, scope_amounts, params["scope_desc"]).items():
            by_name[vendor]["anomalies"] += extra
        screen_in = []
        for vb in vbs:
            v = by_name[vb.name]
            text = "\n".join(l.text for l in vb.doc.clean_lines())
            screen_in.append(
                {
                    "vendor": vb.name,
                    "lines": [(r["key"], r["amount"]) for r in rows if r["vendor"] == vb.name],
                    "text": text.replace(vb.name, " "),
                    "total": v.get("leveled_total"),
                }
            )
        ref = "\n".join(l.text for l in spec.clean_lines()) if spec is not None else ""
        self._collusion = collusion_screen(screen_in, ref, award_history)
        for p in self._collusion:
            for n in p["vendors"]:
                if "COLLUSION_SIGNALS" not in by_name[n]["flags"]:
                    by_name[n]["flags"].append("COLLUSION_SIGNALS")

    def _recommend(
        self, ranked: list[dict[str, Any]], vendors_out: list[dict[str, Any]], trust_labels: dict[str, str], tie_pct: Any, warnings: list[str]
    ) -> tuple[dict[str, Any], str, list[str]]:
        base = recommendation(ranked, tie_pct)
        win = ranked[0]
        wv = next(v for v in vendors_out if v["vendor"] == win["name"])
        watch = watch_items(wv)
        rec = {**base, "reason": recommendation_reason(base, tie_pct, win, trust_labels, watch)}
        parts = narrative_parts(base, win, vendors_out, watch)
        narrative = " ".join(parts)
        unsupported = verify_numbers(narrative, allowed_numbers(base, tie_pct, win, ranked, vendors_out))
        if unsupported:  # numeric verifier (12.3): drop the narrative rather than show unverified numbers
            warnings.append(f"Narrative removed: unsupported numbers {unsupported}")
            narrative = ""
        return rec, narrative, parts
