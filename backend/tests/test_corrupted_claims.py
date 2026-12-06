"""E-03 corrupted-claims set. Correct outputs of the rules path (A3 bid citations, A8 datasheet citations, a prose
summary built from computed facts) are taken as the good set; errors are planted in copies: wrong page, changed digit,
swapped vendor, unit changed, quote from another document. X-01 (evidence verifier) and X-02 (grounding gate) must
catch 100% of the planted errors and reject 0 of the good claims. Synthetic sample documents only; LLM off."""
import re
from dataclasses import replace
from decimal import Decimal

import pytest

import test_llm_agents as base
from app.trust.evidence import Evidence, VerifyResult, verify
from app.trust.grounding import AllowedFacts, gate_prose
from app.trust.text import token_in

DOCS = {d.filename: d for d in base.BIDS + [base.SPEC, base.SUB] + [d for d, _ in base.LIB]}
RESULTS: dict[str, list] = {"good": [], "bad": []}


def _evidence(src: dict) -> Evidence:
    doc = DOCS[src["filename"]]
    vt = src.get("value_text") or ""
    value = Decimal(str(src["_value"])) if src.get("_value") is not None else None
    return Evidence(doc.sha256[:16], src["page"], src["quote"], vt, value, src.get("_unit"), tuple(src["bbox"]), "text", None)


def _check(ev: Evidence, filename: str) -> VerifyResult:
    return verify(ev, DOCS[filename])


def _good_sources() -> list[dict]:
    router_off = base.Fake()
    base.router.set_transport(router_off, always_available=False)
    try:
        a3 = base._a3()
        a8 = base.AlternativesAgent().run("SWG-01", base.SPEC, base.LIB)
    finally:
        base.router.set_transport(None)
    out = []
    for s in a3.sources + a8.sources:
        if s.get("type") != "document" or not s.get("verified") or s.get("filename") not in DOCS:
            continue
        s = dict(s)
        if s.get("value_text"):
            from app.trust.text import parse_number
            s["_value"] = parse_number(s["value_text"])
        out.append(s)
    return out


GOOD = _good_sources()


def _unique_on_page(quote: str, doc, page: int) -> bool:
    return not any(token_in(quote, p.clean_text) for p in doc.pages if p.number != page)


def _other_doc(filename: str):
    return next(d for n, d in DOCS.items() if n != filename and n.startswith("bid_")) if filename.startswith("bid_") else DOCS["bid_vendor_A.pdf"]


def _bump_digit(text: str) -> str | None:
    m = re.search(r"[1-8]", text)
    return None if m is None else text[:m.start()] + str(int(m.group(0)) + 1) + text[m.end():]


def _corruptions(src: dict):
    """(kind, filename to check against, corrupted Evidence)."""
    ev, fn = _evidence(src), src["filename"]
    doc = DOCS[fn]
    if _unique_on_page(src["quote"], doc, src["page"]):
        other = src["page"] + 1 if any(p.number == src["page"] + 1 for p in doc.pages) else src["page"] - 1
        yield "wrong_page", fn, replace(ev, page=other if other >= 1 else 99)
    bumped = _bump_digit(src["quote"])
    if bumped and not any(token_in(bumped, p.clean_text) for p in doc.pages):
        yield "changed_digit_in_quote", fn, replace(ev, quote=bumped)
    if ev.value is not None:
        yield "changed_digit_in_value", fn, replace(ev, value=ev.value + 1 if ev.value < 10 else ev.value * Decimal("1.1"))
    other = _other_doc(fn)
    if not any(token_in(src["quote"], p.clean_text) for p in other.pages):
        yield "swapped_vendor_document", other.filename, replace(ev, doc_id=other.sha256[:16])
    foreign = next((l.text for d in DOCS.values() if d is not doc for l in d.clean_lines()
                    if len(l.text) > 20 and not any(token_in(l.text, p.clean_text) for p in doc.pages)), None)
    if foreign:
        yield "quote_from_another_document", fn, replace(ev, quote=foreign)
    m = re.search(r"(\d[\d,.]*)\s*(kV|kA|A)\b", src["quote"])
    if m:
        wrong = {"kV": "kA", "kA": "kV", "A": "kV"}[m.group(2)]
        yield "unit_changed", fn, replace(ev, value_text=m.group(0), value=Decimal(m.group(1).replace(",", "")), unit=wrong)


def test_good_set_is_large_enough():
    assert len(GOOD) >= 20 and sum(1 for s in GOOD if s.get("_value") is not None) >= 10


@pytest.mark.parametrize("i", range(len(GOOD)))
def test_good_citation_passes(i):
    src = GOOD[i]
    r = _check(_evidence(src), src["filename"])
    RESULTS["good"].append(r is VerifyResult.VERIFIED)
    assert r is VerifyResult.VERIFIED, (src["quote"], r)


@pytest.mark.parametrize("i", range(len(GOOD)))
def test_planted_errors_caught(i):
    src = GOOD[i]
    for kind, fn, ev in _corruptions(src):
        r = _check(ev, fn)
        RESULTS["bad"].append((kind, r is not VerifyResult.VERIFIED))
        assert r is not VerifyResult.VERIFIED, (kind, src["quote"], ev)


def test_unit_conversion_is_not_a_false_reject():
    src = next(s for s in GOOD if re.search(r"\b15 kV\b", s["quote"]))
    ev = replace(_evidence(src), value_text="15 kV", value=Decimal(15000), unit="V")
    assert _check(ev, src["filename"]) is VerifyResult.VERIFIED


# ------------------------------------------------------------------ X-02 prose built from computed facts
FACTS = AllowedFacts.from_values({"winner": "Vendor C Power Systems (synthetic)", "winner_short": "Vendor C",
                                  "leveled": 40000000, "display": "INR 4.00 Cr", "runner": "Vendor B", "runner_total": 41800000,
                                  "date": "2027-03-01", "part": "SWG-01"})
GOOD_PROSE = ["Vendor C has the lowest leveled total at INR 4.00 Cr.",
              "Vendor B follows at INR 4.18 Cr.",
              "Package SWG-01 should be ordered by 2027-03-01."]
BAD_PROSE = [("changed_digit", "Vendor C has the lowest leveled total at INR 4.01 Cr."),
             ("changed_digit", "Vendor B follows at INR 4.81 Cr."),
             ("swapped_vendor", "Vendor A has the lowest leveled total at INR 4.00 Cr."),
             ("wrong_date", "Package SWG-01 should be ordered by 2027-03-10."),
             ("wrong_part", "Package SWG-02 should be ordered by 2027-03-01."),
             ("unit_changed", "Vendor C has the lowest leveled total at INR 4.00 lakh.")]


@pytest.mark.parametrize("text", GOOD_PROSE)
def test_good_prose_kept(text):
    out = gate_prose(text, FACTS, "TEMPLATE")
    RESULTS["good"].append(not out.dropped)
    assert out.text == text


@pytest.mark.parametrize("kind,text", BAD_PROSE)
def test_bad_prose_replaced(kind, text):
    out = gate_prose(text, FACTS, "TEMPLATE")
    RESULTS["bad"].append((kind, bool(out.dropped)))
    assert out.text == "TEMPLATE"


def test_catch_rate_100_and_zero_false_rejects():
    caught = [ok for _, ok in RESULTS["bad"]]
    kinds = {k for k, _ in RESULTS["bad"]}
    assert len(caught) >= 60 and all(caught), f"catch rate {sum(caught)}/{len(caught)}"
    assert all(RESULTS["good"]), f"false rejects {RESULTS['good'].count(False)}"
    assert {"wrong_page", "changed_digit_in_quote", "changed_digit_in_value", "swapped_vendor_document",
            "quote_from_another_document", "unit_changed", "swapped_vendor", "wrong_date"} <= kinds
    print(f"E-03: caught {sum(caught)}/{len(caught)} planted errors; false rejects {RESULTS['good'].count(False)}/{len(RESULTS['good'])}")
