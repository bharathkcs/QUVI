"""X-02: claim types and the grounding gate for prose."""
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import get_engine, init_db
from app.models import LlmCall
from app.trust.grounding import AllowedFacts, ClaimType, classify_sentence, extract_claims, gate_prose, prose_or_template

FACTS = AllowedFacts.from_values({"winner": "Vendor C", "leveled_total": 40000000, "display": "INR 4.00 Cr",
                                  "runner_up": "Vendor B", "date": "2027-03-01", "part": "VCB-12-630"})
TEMPLATE = "Vendor C has the lowest leveled total at INR 4.00 Cr."


def _session():
    init_db()
    return sessionmaker(get_engine(), expire_on_commit=False)()


def test_extract_claims_types():
    c = extract_claims("Vendor C at INR 3.9 Cr on 2027-03-01 with breaker VCB-12-631 and Acme Switchgear Pvt Ltd.")
    assert 39000000 in c.numbers and "2027-03-01" in c.dates
    assert "VCB-12-631" in c.parts and "Vendor C" in c.names and "Acme Switchgear Pvt Ltd" in c.names
    assert 2027 not in c.numbers and 12 not in c.numbers                 # dates and part numbers are not loose numbers


def test_classify_sentence():
    assert classify_sentence("Vendor C is cheapest at INR 4.00 Cr.") == ClaimType.DETERMINISTIC_FACT
    assert classify_sentence("This looks like a sensible choice.") == ClaimType.INTERPRETATION


def test_wrong_amount_replaced_and_logged():
    db = _session()
    rid = "gate-acceptance-r1"                      # other tests (agents' narratives) also log gate rows; key on our run id
    before = db.scalar(select(LlmCall).where(LlmCall.run_id == rid).limit(1))
    assert before is None
    out = gate_prose("Vendor C at INR 3.9 Cr is cheapest.", FACTS, TEMPLATE, db=db, purpose="a3.narrative", run_id=rid)
    db.commit()
    assert out.text == TEMPLATE and out.dropped and out.dropped[0]["unsupported"]["numbers"] == [39000000.0]
    row = db.scalar(select(LlmCall).where(LlmCall.purpose == "grounding.gate:a3.narrative", LlmCall.run_id == rid))
    assert row is not None and row.response_ok is False and "3.9 Cr" in row.error


def test_grounded_sentences_kept_template_used_once():
    text = ("Vendor C at INR 4.00 Cr is cheapest. Vendor B quoted later delivery than 2027-03-01. "
            "Vendor D is cheaper. Breaker VCB-12-999 is offered.")
    out = gate_prose(text, FACTS, TEMPLATE)
    assert out.text.startswith("Vendor C at INR 4.00 Cr is cheapest. Vendor B quoted later delivery than 2027-03-01.")
    assert out.text.count(TEMPLATE) == 1 and len(out.dropped) == 2
    assert "Vendor D" not in out.text and "VCB-12-999" not in out.text


def test_interpretation_with_no_new_facts_kept():
    out = gate_prose("This is a sensible choice given the scope.", FACTS, TEMPLATE)
    assert out.text == "This is a sensible choice given the scope." and not out.dropped


def test_unknown_date_and_lakh_amount_dropped():
    assert gate_prose("Delivery by 2027-04-01.", FACTS, TEMPLATE).dropped
    assert gate_prose("Freight adds Rs 18 lakh.", FACTS, TEMPLATE).dropped
    assert not gate_prose("Total is 4,00,00,000.", FACTS, TEMPLATE).dropped


def test_llm_off_is_template_only(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "off")
    called = []
    out = prose_or_template(lambda: called.append(1) or "Vendor C at INR 4.00 Cr.", FACTS, TEMPLATE)
    assert out.text == TEMPLATE and called == [] and out.source == "template"


def test_llm_on_gates_model_prose(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cloud")
    out = prose_or_template(lambda: "Vendor C at INR 3.9 Cr is cheapest.", FACTS, TEMPLATE)
    assert out.text == TEMPLATE and out.source == "model_gated"
    out = prose_or_template(lambda: None, FACTS, TEMPLATE)
    assert out.text == TEMPLATE and out.source == "template"
