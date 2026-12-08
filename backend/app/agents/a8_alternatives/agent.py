"""A8 Alternatives (spec section 9, A8). Only products that exist as datasheets in the
library are ever returned (TT-14); each requirement verdict comes from the A4 rules engine."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import re
import time

from app.agents.a4_submittal.agent import (ALIASES, Requirement, _decide_special, _label_of, _norm, extract_requirements,
                                           find_submittal_line, parse_value, requirements_for)
from app.agents.a5_lead_time.agent import benchmark_for
from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.parsing.pdf import ParsedDocument, unreadable_report
from app.rules.submittal_rules import COMPLIES, MISSING, NEEDS_REVIEW, Verdict, decide, is_not_provided
from app.trust.citations import source_for_line

if TYPE_CHECKING:
    from app.llm.router import LLMResult
    from app.parsing.pdf import Line

PRODUCT_OPERATORS = {"min", "max", "equals", "one_of_or_better", "equals_or_approved_equal"}


def datasheet_meta(doc: ParsedDocument) -> dict[str, Any]:
    meta = {}
    for ln in doc.clean_lines():
        m = re.match(r"^Product datasheet\s*[-–:]\s*(.+)$", ln.text, re.I)
        if m:
            meta["product"] = m.group(1).strip()
        for k in ("manufacturer", "category"):
            m = re.match(rf"^{k}\s*:\s*(.+)$", ln.text, re.I)
            if m:
                meta[k] = m.group(1).strip()
    return meta


# ------------------------------------------------------------------ LLM path (spec 9 A8 step 1, 11, 12)
_DS_CACHE: dict[str, dict[str, Any]] = {}          # document sha256 -> verified extraction (one call per datasheet)


def llm_datasheet(doc: ParsedDocument, run_id: str | None = None) -> tuple[dict[str, Any] | None, LLMResult | None]:
    """`a8.extract_datasheet`, once per datasheet (cached by the document's sha256). Only parameters whose quote is on
    a clean datasheet line and whose value is written on it are kept; product / manufacturer must pass the
    fabrication guard. Returns (extraction | None, llm_result | None)."""
    from app.llm import router
    from app.trust.fabrication import check_fields
    from app.trust.grounding import locate, page_sources, source_page, verified_in
    if not router.prompt_available("a8.extract_datasheet"):
        return None, None
    if doc.sha256 in _DS_CACHE:
        return _DS_CACHE[doc.sha256], None
    srcs = page_sources(doc)
    res = router.try_complete("a8.extract_datasheet", {}, sources=srcs, run_id=run_id)
    if res is None:
        return None, None
    corpus = "\n".join(x.text for x in srcs)
    out: dict[str, Any] = {"meta": {}, "params": []}
    for k in ("product_name", "manufacturer"):
        q = getattr(res.data, k)
        if q.value and q.quote and verified_in(q.quote, corpus) and verified_in(q.value, q.quote) and check_fields({k: q.value}, corpus).ok:
            out["meta"]["product" if k == "product_name" else k] = q.value.strip()
    for prm in res.data.parameters:
        line = locate(prm.quote, doc, source_page(prm.source_id))
        if line is None or (prm.value and not verified_in(prm.value, line.text)):
            continue
        out["params"].append((prm.parameter, line))
    _DS_CACHE[doc.sha256] = out
    return out, res


def _llm_hit(req: Requirement, ext: dict[str, Any] | None) -> tuple[Any, str | Any] | None:
    """The datasheet line the model cited for this requirement's parameter (name matched by the same fuzzy rule)."""
    if not ext:
        return None
    from rapidfuzz import fuzz
    keys = [req.parameter] + ALIASES.get(req.parameter, [])
    best, score = None, 0.0
    for name, line in ext["params"]:
        sc = max(fuzz.token_set_ratio(_norm(name), _norm(k)) for k in keys)
        if sc > score:
            best, score = line, sc
    if best is None or score < 85:
        return None
    _, val = _label_of(best.text)
    return best, val or best.text


def evaluate(req: Requirement, ds: ParsedDocument, ext: dict[str, Any] | None = None) -> tuple[Verdict, Line | None]:
    hit = _llm_hit(req, ext) or find_submittal_line(req, ds)
    if hit is None:
        return Verdict(MISSING, "not stated in datasheet"), None
    line, val = hit
    if req.operator == "equals_or_approved_equal":           # A8-02: the same type-test rules as A4
        if is_not_provided(val):
            return Verdict(MISSING, "certificate not stated"), line
        return _decide_special(req, val), line
    if req.operator in ("min", "max", "equals", "one_of_or_better"):
        v, u = parse_value(req, val)
        return decide(req.operator, req.value, req.unit, v, u), line
    return _decide_special(req, val), line


_LEAD_LINE = re.compile(r"^\s*(?:lead\s*time|delivery(?:\s*time)?)\s*[:\-]\s*(.+)$", re.I)
WEEKS_TO_DAYS = 7


def _lead_line(doc: ParsedDocument) -> tuple[Line, str | Any] | None:
    for ln in doc.clean_lines():
        m = _LEAD_LINE.match(ln.text)
        if m:
            return ln, m.group(1)
    return None


def product_lead_time(text: str | None, vendor: str | None = None, history: list[dict[str, Any]] | None = None,
                      category: str | None = None) -> dict[str, Any] | None:
    """A8-03: the product's own lead time read by the A5 quote parser; with the A5 vendor slip shift
    (A5-02) when the vendor has a delivery history. None when no weeks can be read."""
    if not text:
        return None
    from app.agents.a5_lead_time.quote_parser import parse_quote
    q = parse_quote(text)
    if not q.weeks:
        return None
    out: dict[str, Any] = {"quoted_weeks": round(q.weeks, 1), "expected_weeks": round(q.weeks, 1), "basis": q.basis, "parsed_from": q.parsed_from,
           "vendor_shift": None, "label": "as stated by the vendor - confirm with vendor"}
    if history:
        import math

        from app.agents.a5_lead_time.history import category_log_means, vendor_slip_shift
        means = category_log_means()
        cm = means.get(category or "", sum(means.values()) / len(means) if means else 0.0)
        s = vendor_slip_shift(history, cm, vendor)
        out["vendor_shift"] = {k: s[k] for k in ("vendor", "n", "weight", "log_shift", "text")}
        out["expected_weeks"] = round(q.weeks * math.exp(s["log_shift"]), 1)
        out["label"] = "stated lead time with the A5 vendor shift"
    return out


def _schedule_effect(
    network: dict[str, Any] | None, product: str, lead: dict[str, Any] | None
) -> tuple[float | None, dict[str, Any] | None, str | None]:
    """A8-05: project days saved (P80 finish) by A7-04 recovery_effect when this product replaces the planned one."""
    if not network:
        return None, None, "Needs the project network (A7 nodes, links and arrival samples) to compute days saved."
    if not lead or lead.get("expected_weeks") is None or network.get("current_lead_weeks") is None:
        return None, None, "No product lead time (or no current lead time) to compare; days saved not computed."
    import numpy as np

    from app.agents.a7_delivery_risk.network import recovery_effect

    item, samples = network["item"], network["samples"]
    delta = (float(lead["expected_weeks"]) - float(network["current_lead_weeks"])) * WEEKS_TO_DAYS
    eff = recovery_effect(network["nodes"], network["links"], samples, item, np.asarray(samples[item], float) + delta, action=f"switch to {product}")
    eff = {k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in eff.items()}
    return eff["project_days_saved_p80"], eff, None


def _is_specified(meta: dict[str, Any], specified: dict[str, Any] | None) -> bool:
    """A8-04: the specified product is not its own alternative (part number, and manufacturer when given)."""
    from rapidfuzz import fuzz

    from app.trust.text import token_in

    if not specified or not specified.get("part_number"):
        return False
    if not token_in(specified["part_number"], meta.get("product") or ""):
        return False
    maker = specified.get("manufacturer")
    return not maker or fuzz.token_set_ratio(_norm(maker), _norm(meta.get("manufacturer") or "")) >= 90


def _cited_value(req: Requirement, line: Line | None) -> float | None:
    """X-01: the number read from the cited line, so the citation's value step runs (None for non-numeric values)."""
    if line is None or req.operator not in ("min", "max", "equals"):
        return None
    v, _ = parse_value(req, line.text.split(":", 1)[-1])
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _category_lead(bm: dict[str, Any] | None, book: SourceBook) -> dict[str, Any] | None:
    """The benchmark's category lead-time estimate (None when the category has no benchmark)."""
    if not bm:
        return None
    sid: str | None = book.add(
        {"type": "benchmark", "description": f"{bm['benchmark_id']} {bm['category']} {bm['rating']}", "url": bm["source_url"]}
    )
    return {
        "low_weeks": bm["low_weeks"],
        "typical_weeks": bm["typical_weeks"],
        "high_weeks": bm["high_weeks"],
        "label": "category estimate - confirm with vendor",
        "source_ids": [sid],
    }


def _check_rows(reqs: list[Requirement], doc: ParsedDocument, ext: dict[str, Any] | None, book: SourceBook) -> list[dict[str, Any]]:
    rows = []
    for r in reqs:
        v, line = evaluate(r, doc, ext)
        sid = book.add(source_for_line("", doc, line, value=_cited_value(r, line))) if line is not None else None
        rows.append(
            {
                "req_code": r.code,
                "parameter": r.parameter,
                "spec": r.spec_text(),
                "verdict": v.verdict,
                "rule": v.rule,
                "source_ids": [sid] if sid else [],
                "mandatory": r.mandatory,
            }
        )
    return rows


def _llm_confidence(conf: float, top: dict[str, Any], book: SourceBook) -> float:
    """12.5: model extraction, rule verdicts."""
    from app.trust.confidence import raw_confidence

    docs = [x for x in book.items if x.get("type") == "document" and "verified" in x]
    return min(
        conf,
        round(
            raw_confidence(
                citations=sum(x["verified"] for x in docs) / len(docs) if docs else None,
                method="llm",
                completeness=top["requirements_met"] / max(1, top["requirements_total"]),
            ),
            2,
        ),
    )


class AlternativesAgent(BaseAgent):
    code, name, version = "A8", "alternatives", "1.0.0"

    def run(
        self,
        item_code: str,
        spec: ParsedDocument,
        library: list[tuple[ParsedDocument, dict[str, Any]]],
        category: str = "switchgear",
        bench_category: str = "MV switchgear",
        rating: str | None = "15kV",
        specified: dict[str, Any] | None = None,
        network: dict[str, Any] | None = None,
    ) -> Envelope:
        t0 = time.perf_counter()
        book = SourceBook()
        run_id = self.new_run_id()
        unread_rows, unread_notes = unreadable_report([spec, *(d for d, _ in library)])
        from app.llm import router

        llm_on = router.prompt_available("a8.extract_datasheet")
        llm_results: list[Any] = []
        if llm_on:
            all_reqs, llm_results, _w = requirements_for(spec, run_id)
        else:
            all_reqs = extract_requirements(spec)[0]
        # product requirements only: commercial terms (warranty, FAT, manuals) are not properties of a datasheet product
        reqs = [r for r in all_reqs if r.operator in PRODUCT_OPERATORS and r.parameter.lower() != "warranty"]
        lead = _category_lead(benchmark_for(bench_category, rating), book)
        cands, excluded = [], []
        for doc, extra in library:
            meta = {**datasheet_meta(doc), **(extra or {})}
            if meta.get("category", "").lower() != category.lower():
                continue
            if _is_specified(meta, specified):
                excluded.append({"product": meta.get("product", doc.filename), "datasheet": doc.filename,
                                 "reason": "specified product (part number and manufacturer match)"})
                continue
            ext = None
            if llm_on:
                ext, ds_result = llm_datasheet(doc, run_id)
                llm_results += [ds_result] if ds_result else []
                if ext:
                    meta = {**ext["meta"], **meta}  # rule-read header and library metadata win
            cands.append(self._candidate(doc, meta, ext, reqs, book, bench_category, lead, network))
        cands.sort(key=lambda c: (not c["all_mandatory_met"], not c["needs_confirmation"], -c["requirements_met"], c["product"]))
        qualifying = [c for c in cands if c["all_mandatory_met"]]
        env = (self._no_match(item_code, run_id, cands, lead, excluded, book, t0, llm_results) if not cands or not qualifying
               else self._matched(item_code, run_id, cands, qualifying, lead, excluded, book, t0, llm_results))
        env.result["unreadable_pages"] = unread_rows
        env.warnings = [*env.warnings, *unread_notes]
        return env

    def _candidate(self, doc: ParsedDocument, meta: dict[str, Any], ext: dict[str, Any] | None, reqs: list[Requirement],
                   book: SourceBook, bench_category: str, lead: dict[str, Any] | None, network: dict[str, Any] | None) -> dict[str, Any]:
        rows = _check_rows(reqs, doc, ext, book)
        met = sum(x["verdict"] == COMPLIES for x in rows)
        mand_ok = all(x["verdict"] == COMPLIES for x in rows if x["mandatory"])  # "needs review" is not "meets"
        pending = not mand_ok and all(x["verdict"] in (COMPLIES, NEEDS_REVIEW) for x in rows if x["mandatory"])
        gaps = [f"{x['parameter']}: {x['rule']}" for x in rows if x["verdict"] != COMPLIES]
        ds_sid = book.add({"type": "document", "filename": doc.filename, "description": "datasheet", "url": meta.get("source_url")})
        product = meta.get("product", doc.filename)
        plead = self._product_lead(doc, meta, bench_category, lead, book)
        saved, effect, note = _schedule_effect(network, product, plead)
        return {
            "product": product,
            "manufacturer": meta.get("manufacturer"),
            "datasheet": doc.filename,
            "datasheet_source_id": ds_sid,
            "source_url": meta.get("source_url"),
            "origin": meta.get("origin", "library"),          # "web": fetched catalogue datasheet (TRACK03 Step 8)
            "requirements_met": met,
            "requirements_total": len(rows),
            "all_mandatory_met": mand_ok,
            "needs_confirmation": pending,
            "needs_review": [x["parameter"] for x in rows if x["verdict"] == NEEDS_REVIEW],
            "gaps": gaps,
            "checks": rows,
            "lead_time": plead,
            "project_days_saved": saved,
            "schedule_effect": effect,
            "schedule_note": note,
        }

    def _no_match(self, item_code: str, run_id: str, cands: list[dict[str, Any]], lead: dict[str, Any] | None,
                  excluded: list[dict[str, Any]], book: SourceBook, t0: float, llm_results: list[Any]) -> Envelope:
        draft = {
            "subject": f"Request for equivalent products: {item_code}",
            "body": "Dear supplier,\n\nPlease propose products equivalent to our specification (attached), with datasheets "
            "and type-test certificates, and your current lead time.\n\nRegards",
        }
        maybe = [c["product"] for c in cands if c["needs_confirmation"]]
        msg = (
            "No verified alternatives in your library. Upload datasheets or ask vendors for equivalents."
            if not cands
            else f"None of the {len(cands)} datasheet(s) meets all mandatory requirements."
            + (f" {len(maybe)} may qualify once an engineer confirms: {', '.join(maybe)}." if maybe else "")
        )
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=run_id,
            subject={"type": "item", "id": item_code, "code": item_code},
            status="insufficient_data",
            summary=msg,
            result={"item_code": item_code, "alternatives": cands, "category_lead_time": lead, "request_draft": draft, "excluded": excluded},
            confidence=0.0 if not cands else 0.5,
            confidence_band="low",
            handoff_reason=msg,
            sources=book.items,
            run_meta=self._meta(t0, llm_results),
        )

    def _matched(self, item_code: str, run_id: str, cands: list[dict[str, Any]], qualifying: list[dict[str, Any]],
                 lead: dict[str, Any] | None, excluded: list[dict[str, Any]], book: SourceBook, t0: float,
                 llm_results: list[Any]) -> Envelope:
        top = qualifying[0]
        summ = (
            f"{len(qualifying)} of {len(cands)} datasheet product(s) meet all mandatory requirements; best: {top['product']} "
            f"({top['requirements_met']}/{top['requirements_total']})."
        )
        conf = _llm_confidence(0.8, top, book) if llm_results else 0.8
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=run_id,
            subject={"type": "item", "id": item_code, "code": item_code},
            status="needs_human",
            summary=summ,
            result={"item_code": item_code, "alternatives": cands, "category_lead_time": lead, "excluded": excluded},
            confidence=conf,
            confidence_band=band(conf),
            handoff_reason="Confirm technical equivalence and lead time with the vendor.",
            sources=book.items,
            run_meta=self._meta(t0, llm_results),
        )

    @staticmethod
    def _product_lead(
        doc: ParsedDocument, meta: dict[str, Any], bench_category: str, cat_lead: dict[str, Any] | None, book: SourceBook
    ) -> dict[str, Any]:
        """A8-03: vendor quote (library metadata `quote_text`) first, then the datasheet's lead-time line, else the
        category estimate (no per-product number)."""
        hist, vendor = meta.get("vendor_history"), meta.get("vendor")
        pl = product_lead_time(meta.get("quote_text"), vendor, hist, bench_category)
        if pl is not None:
            return {**pl, "source": "quote", "source_ids": []}
        hit = _lead_line(doc)
        pl = product_lead_time(hit[1], vendor, hist, bench_category) if hit else None
        if pl is not None and hit is not None:
            return {**pl, "source": "datasheet", "source_ids": [book.add(source_for_line("", doc, hit[0], value=pl["quoted_weeks"]))]}
        return {
            "source": "category",
            "quoted_weeks": None,
            "expected_weeks": None,
            "vendor_shift": None,
            "typical_weeks": (cat_lead or {}).get("typical_weeks"),
            "label": "category estimate - confirm with vendor",
            "source_ids": list((cat_lead or {}).get("source_ids", [])),
        }

    @staticmethod
    def _meta(t0: float, llm_results: list[Any]) -> RunMeta:
        meta = RunMeta(latency_ms=int((time.perf_counter() - t0) * 1000))
        if llm_results:
            from app.llm.router import merge_meta

            meta = RunMeta(**{**merge_meta(llm_results, meta.model_dump()), "latency_ms": meta.latency_ms})
        return meta
