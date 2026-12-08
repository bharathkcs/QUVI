"""A3 LLM path (spec 9 A3 steps 2, 3, 10, 11; spec 11, 12). Only used when a prompt is available
(LLM_MODE != off). Every model value must be grounded on a clean line of the bid; rules fill the rest, and on
disagreement the rules value is kept (A3-10)."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import re

from app.agents.a3_bid_leveling.extract import _ADVANCE, Evidence, VendorBid, vendor_name
from app.parsing.pdf import Line, ParsedDocument
from app.trust.numbers import verify_numbers

if TYPE_CHECKING:
    from app.llm.router import LLMResult

# --------------------------------------------------------------------------------------------- LLM path (spec 11, 12)
_TERM_FIELDS = ("validity_days", "delivery_weeks", "warranty_months")
_CAT_ALIAS = {"payment": "payment_terms", "escalation": "price_escalation", "testing": "testing_commissioning",
              "commissioning": "testing_commissioning", "transport": "freight", "tax": "taxes"}


def _clause_key(c: Any) -> tuple[Any, ...]:
    return (c.category, c.clause_type, c.amount)


def _bid_fields(be: Any) -> dict[str, Any]:
    """Critical fields compared across self-consistency runs (11.2: prices, ratings, dates)."""
    out = {"quoted_total": be.quoted_total}
    out.update({f: getattr(be.terms, f) for f in _TERM_FIELDS})
    return out


def _make_reask(variables: dict[str, Any], srcs: list[Any], run_id: str | None, results: list[Any]) -> Any:
    """A re-ask callable: asks the model again with only the given page; its result is appended to `results`."""
    from app.llm import router

    def reask(page: int | None) -> Any:
        if page is None:
            return None
        r = router.try_complete("a3.extract_bid", variables, sources=[s for s in srcs if s.page == page], run_id=run_id, cacheable=False)
        if r is not None:
            results.append(r)
        return r.data if r else None

    return reask


def _consistent_fields(doc: ParsedDocument, runs: list[Any], first: Any, reask: Any, warns: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Critical fields across runs; a disagreement gets a targeted re-ask. Returns (fields, low-confidence field names)."""
    from app.trust.grounding import source_page

    fields = _bid_fields(first)
    low_conf: list[str] = []
    page_of = {"quoted_total": source_page(first.total_source_id)}
    page_of.update({f: source_page(first.terms.source_ids.get(f)) for f in _TERM_FIELDS})
    for f in fields:
        vals = [_bid_fields(r.data)[f] for r in runs]
        if len(set(map(repr, vals))) <= 1:
            continue
        low_conf.append(f)  # disagreement: targeted re-ask with that page only
        again = reask(page_of.get(f))
        fields[f] = _bid_fields(again)[f] if again is not None and _bid_fields(again)[f] in vals else None
        warns.append(f"{doc.filename}: runs disagreed on {f}; " + ("re-asked on its page." if fields[f] is not None else "value not used."))
    return fields, low_conf


def _stable_clauses(doc: ParsedDocument, runs: list[Any], first: Any, reask: Any, warns: list[str]) -> list[Any]:
    """Clauses present in every run, or confirmed by a re-ask on their page; the rest are dropped with a warning."""
    from app.trust.grounding import source_page

    keys = [set(map(_clause_key, r.data.clauses)) for r in runs]
    stable = set.intersection(*keys) if keys else set()
    clauses = []
    for c in first.clauses:
        if _clause_key(c) in stable:
            clauses.append(c)
            continue
        again = reask(source_page(c.source_id))
        if again is not None and _clause_key(c) in set(map(_clause_key, again.clauses)):
            clauses.append(c)
        else:
            warns.append(f"{doc.filename}: clause '{c.quote[:60]}' not confirmed across runs; not used.")
    return clauses


def _grounded(doc: ParsedDocument, warns: list[str], quote: str | None, sid: str | None, value: float | None, what: str) -> Line | None:
    """The clean line a model quote points at, only if the quote is found there and `value` is written on it."""
    from app.trust.grounding import locate, source_page
    from app.trust.numbers import numbers_in

    line = locate(quote, doc, source_page(sid))
    if line is None:
        warns.append(f"{doc.filename}: {what} quote could not be found on the page; value not used.")
        return None
    if value is not None and not any(abs(value - n) < 1e-6 for n in numbers_in(line.text)):
        warns.append(f"{doc.filename}: {what} {value:g} is not written on the cited line; value not used.")
        return None
    return line


def _apply_term(vb: VendorBid, doc: ParsedDocument, first: Any, f: str, attr: str, value: Any, warns: list[str]) -> None:
    """Set one term (validity / delivery / warranty) from the model if its value is written on the cited line."""
    from app.trust.numbers import numbers_in

    ln = _grounded(doc, warns, first.terms.quotes.get(f), first.terms.source_ids.get(f), None, f.replace("_", " "))
    if ln is None:
        return
    ok = any(abs(value - n) < 1e-6 for n in numbers_in(ln.text)) or (
        f == "warranty_months" and any(abs(value - 12 * n) < 1e-6 for n in numbers_in(ln.text))
    )
    if not ok:
        warns.append(f"{doc.filename}: {f.replace('_', ' ')} {value:g} is not written on the cited line; value not used.")
        return
    setattr(vb, f, int(value) if f != "warranty_months" else float(value))
    setattr(vb, f"{attr}_line", ln)


def _apply_fields(vb: VendorBid, doc: ParsedDocument, first: Any, fields: dict[str, Any], warns: list[str]) -> None:
    if fields["quoted_total"] is not None:
        ln = _grounded(doc, warns, first.total_quote, first.total_source_id, fields["quoted_total"], "total price")
        if ln is not None:
            vb.quoted_total, vb.total_line = float(fields["quoted_total"]), ln
    for f, attr in (("validity_days", "validity"), ("delivery_weeks", "delivery"), ("warranty_months", "warranty")):
        if fields[f] is not None:
            _apply_term(vb, doc, first, f, attr, fields[f], warns)


def _apply_clause(vb: VendorBid, doc: ParsedDocument, c: Any, codes: set[str], warns: list[str]) -> None:
    """File one grounded model clause as scope evidence, taxes-extra, payment terms or price escalation."""
    from app.trust.numbers import numbers_in

    ln = _grounded(doc, warns, c.quote, c.source_id, None, "clause")
    if ln is None:
        return
    amount = c.amount
    if amount is not None and not any(abs(amount - n) < 1e-6 for n in numbers_in(ln.text)):
        warns.append(f"{doc.filename}: clause amount {amount:g} is not written on the cited line; amount not used.")
        amount = None
    cat = (c.category or "other").lower()
    cat = _CAT_ALIAS.get(cat, cat)
    if cat in codes and c.clause_type in ("INCLUSION", "EXCLUSION"):
        kind = "excl" if c.clause_type == "EXCLUSION" else "incl"
        implicit = kind == "excl" and amount is None and bool(re.search(r"\bex-?works\b", ln.text, re.I))
        vb.scope.setdefault(cat, []).append(Evidence(kind, amount if kind == "excl" else None, ln, implicit=implicit))
    elif cat == "taxes" and c.clause_type == "EXCLUSION":
        vb.taxes_extra = ln
    elif cat == "payment_terms":
        m = _ADVANCE.search(ln.text)
        vb.conditions.append({"category": "payment_terms", "line": ln, "text": f"{m.group(1)}% advance" if m else ln.text})
    elif cat == "price_escalation" and c.clause_type != "INCLUSION":
        vb.conditions.append(
            {"category": "price_escalation", "line": ln, "text": "price variation clause (IEEMA)" if "ieema" in ln.text.lower() else ln.text}
        )


def llm_extract_bid(
    doc: ParsedDocument, scope: list[dict[str, Any]], run_id: str | None = None
) -> tuple[VendorBid | None, list[LLMResult], list[str], float | None]:
    """A3 step 3 with `a3.extract_bid`, run LLM_SELF_CONSISTENCY_RUNS times. Fields that disagree get confidence 0.5
    and are re-asked with only the page they came from; a value is used only if its quote is found on a clean line
    of the bid (citation verifier) and its number is on that line (numeric verifier). Suspicious lines never enter
    the context. Returns (VendorBid | None, llm_results, warnings, agreement)."""
    from app.llm import router
    from app.trust.grounding import page_sources

    if not router.prompt_available("a3.extract_bid"):
        return None, [], [], None
    srcs = page_sources(doc)
    if not srcs:
        return None, [], [], None
    variables = {"vendor_hint": vendor_name(doc), "scope": scope, "scope_codes": [s["code"] for s in scope]}
    try:
        runs, agree = router.consistent("a3.extract_bid", variables, sources=srcs, run_id=run_id)
    except (router.LLMUnavailable, router.LLMFailed) as e:
        return None, [], [f"{doc.filename}: model extraction failed ({e}); rules used instead."], None
    results = list(runs)
    warns: list[str] = []
    first = runs[0].data
    reask = _make_reask(variables, srcs, run_id, results)
    fields, low_conf = _consistent_fields(doc, runs, first, reask, warns)
    clauses = _stable_clauses(doc, runs, first, reask, warns)
    vb = VendorBid(doc, vendor_name(doc))
    _apply_fields(vb, doc, first, fields, warns)
    codes = {s["code"] for s in scope}
    for c in clauses:
        _apply_clause(vb, doc, c, codes, warns)
    vb.llm_low_confidence = low_conf
    return vb, results, warns, agree


_RULES_ONLY = (
    "currencies",
    "alternates",
    "total_labelled",
    "total_currency",
    "total_computed",
    "total_mismatch",
    "tax_basis",
    "tax_rate",
    "tax_line",
    "boq",
    "currency_assumed",
    "dollar_assumed",
    "delivery_multiple",
    "validity_conflict",
    "rating",
    "rating_line",
)


def _model_total_currency(currencies: set[str]) -> tuple[str, bool]:
    """(currency, assumed) for a total only the model read: the single currency printed in the bid, else INR assumed."""
    return (next(iter(currencies)), False) if len(currencies) == 1 else ("INR", True)


def _merge_bid(llm: VendorBid, det: VendorBid, warnings: list[str]) -> VendorBid:
    """The verified LLM extraction fills what the rules left empty. Where both are set and differ, the RULES value
    is kept (A3-10): `disagreements` records both values and both lines so the user sees them; never silent."""
    for attr in ("quoted_total", "delivery_weeks", "validity_days", "warranty_months"):
        line_attr = "total_line" if attr == "quoted_total" else attr.split("_")[0] + "_line"
        lv, dv = getattr(llm, attr), getattr(det, attr)
        if lv is None and dv is not None:
            setattr(llm, attr, dv)
            setattr(llm, line_attr, getattr(det, line_attr))
        elif lv is not None and dv is not None and abs(float(lv) - float(dv)) > 1e-6:
            llm.disagreements.append(
                {"field": attr, "rules_value": dv, "model_value": lv, "rules_line": getattr(det, line_attr), "model_line": getattr(llm, line_attr)}
            )
            setattr(llm, attr, dv)
            setattr(llm, line_attr, getattr(det, line_attr))
            warnings.append(
                f"{llm.doc.filename}: model and rules disagree on {attr.replace('_', ' ')} ({lv:g} vs {dv:g}); rules value used, both shown."
            )
    model_only_total = det.quoted_total is None and llm.quoted_total is not None
    for attr in _RULES_ONLY:  # facts only the rules read (tax basis, BOQ lines, currencies ...)
        setattr(llm, attr, getattr(det, attr))
    if model_only_total:  # the rules never read a priced total line: currency is not known
        llm.total_currency, llm.currency_assumed = _model_total_currency(det.currencies)
    for code, evs in det.scope.items():  # rule evidence (read from clean lines) backs up each scope line
        mine = llm.scope.setdefault(code, [])
        for e in evs:
            same = next((m for m in mine if (m.line.page, m.line.n) == (e.line.page, e.line.n)), None)
            if same is None:
                mine.append(e)
            elif same.amount is None and e.amount is not None and same.kind == e.kind:  # model amount dropped: rule amount
                same.amount = e.amount
    if not llm.conditions:
        llm.conditions = det.conditions
    if llm.taxes_extra is None:
        llm.taxes_extra = det.taxes_extra
    return llm


def llm_scope(spec: ParsedDocument, template: list[dict[str, Any]], run_id: str | None = None) -> tuple[list[dict[str, Any]], list[LLMResult]]:
    """A3 step 2 with `a3.extract_scope`: scope lines from the spec merged with the template (template first). A model
    line is added only if its description is found in the spec text."""
    from app.llm import router
    from app.trust.grounding import page_sources, verified_in

    if not router.prompt_available("a3.extract_scope"):
        return template, []
    srcs = page_sources(spec)
    res = router.try_complete("a3.extract_scope", {"known_codes": [t["code"] for t in template]}, sources=srcs, run_id=run_id)
    if res is None:
        return template, []
    corpus = "\n".join(s.text for s in srcs)
    out = list(template)
    known = {t["code"] for t in template}
    for ln in res.data.lines:
        if ln.code in known or ln.code == "main_equipment" or not verified_in(ln.description, corpus):
            continue
        out.append({"code": ln.code, "description": ln.description})
        known.add(ln.code)
    return out, [res]


def llm_narrative(facts: list[str], fallback: str, run_id: str | None = None) -> tuple[str, LLMResult | None, str | None]:
    """A3 step 10: `a3.narrative` from computed numbers only; every number must be in the facts (12.3) and no entity
    token may be new (12.2). Returns (text, llm_result | None, warning | None)."""
    from app.llm import router
    from app.trust.fabrication import unsupported_tokens

    if not router.prompt_available("a3.narrative"):
        return fallback, None, None
    res = router.try_complete("a3.narrative", {"facts": facts}, run_id=run_id)
    if res is None:
        return fallback, None, None
    text, corpus = res.data.text.strip(), "\n".join(facts)
    from app.trust.grounding import new_figures
    from app.trust.numbers import numbers_in

    bad = verify_numbers(text, numbers_in(corpus)) + unsupported_tokens(text, corpus) + new_figures(text, corpus)
    from app.trust.grounding import gate_prose

    gate = gate_prose(text, facts, fallback, purpose="a3.narrative", run_id=run_id)  # X-02: drops logged to llm_calls
    bad += [d["sentence"][:60] for d in gate.dropped]
    if bad or "fraud" in text.lower() or not text:
        return fallback, res, f"Model narrative rejected (unsupported: {bad}); computed summary shown."
    return text, res, None


def llm_clarification_emails(clar: list[str], rfq_ref: str | None, run_id: str | None = None) -> tuple[list[dict[str, Any]], list[LLMResult]]:
    """A3 step 11: one clarification email per vendor (temperature 0.3); the user reviews and sends (BR-61)."""
    from app.llm import router
    from app.trust.fabrication import unsupported_tokens

    if not clar or not router.prompt_available("a3.draft_clarifications"):
        return [], []
    by: dict[str, list[str]] = {}
    for q in clar:
        v, _, text = q.partition(": ")
        by.setdefault(v, []).append(text)
    out, results = [], []
    for v, qs in by.items():
        res = router.try_complete("a3.draft_clarifications", {"rfq_ref": rfq_ref or "", "vendor": v, "questions": qs}, run_id=run_id)
        if res is None:
            continue
        results.append(res)
        if unsupported_tokens(res.data.body, " ".join(qs) + f" {rfq_ref} {v}"):
            continue
        out.append({"vendor": v, "subject": res.data.subject, "body": res.data.body, "questions": qs})
    return out, results
