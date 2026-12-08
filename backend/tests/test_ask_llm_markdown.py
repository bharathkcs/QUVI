"""Ask with a model, ask.answer v2.0 (fake transport; no network, synthetic sample project).

Different questions get different answers written by the model; a comparison gets a table and a risk question a numbered
list; the records template appears only when the model is off, failed, or its answer failed the checks (and then it is
labelled); every line is checked (numbers, invented codes, award wording, unknown citations); costs are recorded."""
import re
import time
from typing import Any

import pytest

from app.config import get_settings
from app.db import init_db
from app.llm import cache, router
from app.llm.router import Usage
from app.rag import ask_llm
from app.rag.ask import Index, ask
from app.rag.demo_index import build

A_QUOTE = "Vendor A Switchgear Pvt Ltd (synthetic) quoted price INR 4,20,00,000"
C_QUOTE = "Vendor C Power Systems (synthetic) quoted price INR 4,00,00,000"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    init_db()
    cache.flush()
    monkeypatch.setenv("LLM_MODE", "cloud")
    yield
    router.set_transport(None)
    cache.flush()
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def demo() -> Index:
    return build()[0]


def _system(messages: list[dict[str, Any]]) -> str:
    c = messages[0]["content"]
    return c if isinstance(c, str) else " ".join(x["text"] for x in c)


def _sid(messages: list[dict[str, Any]], needle: str) -> str:
    for m in re.finditer(r'<source id="(S\d+)"[^>]*>\n(.*?)\n</source>', _system(messages), re.S):
        if needle in m.group(2):
            return m.group(1)
    raise AssertionError(f"{needle!r} not in the context")


def _answers(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """What a good model would write for each of the owner's three questions."""
    q = messages[-1]["content"]
    a3 = _sid(messages, A_QUOTE)
    if "Compare" in q:
        md = (f"Vendor C has the lowest leveled total at INR 4,00,00,000 [{a3}].\n\n| Supplier | Quoted price | Delivery | Source |\n"
              f"|---|---|---|---|\n| Vendor A | INR 4,20,00,000 | 64 weeks | [{a3}] |\n| Vendor C | INR 4,00,00,000 | 62 weeks | [{a3}] |")
    elif "risks" in q:
        md = (f"The main risks are short price validity and missing scope in one bid [{a3}].\n\n"
              f"1. **Vendor C's price is valid for 30 days** - it may lapse before the award [{a3}].\n"
              f"2. **Vendor B leaves out freight and site testing** - its price is not comparable [{a3}].")
    else:
        md = f"The award readiness is NOT READY [{a3}]. Vendor A must confirm whether its price includes GST [{a3}]."
    return {"answer_markdown": md, "abstain": False, "follow_ups": ["What is Vendor B's warranty?", "Which bid is cheapest?",
                                                                    "What is the delivery risk?"]}


def _fake(seen: list[Any], answer=_answers):
    def t(model, messages, rm, params):
        seen.append((rm.__name__, model, messages))
        if rm.__name__ == "QueryRewrite":
            return {"queries": []}, Usage(40, 10)
        if rm.__name__ == "AskMarkdown":
            return answer(messages), Usage(1000, 200)
        raise AssertionError(rm.__name__)
    return t


QUESTIONS = ["What are the main risks before awarding?", "Compare the three bids side by side.", "What is the award readiness status?"]


def test_three_questions_get_three_different_model_answers(demo):
    seen: list[Any] = []
    router.set_transport(_fake(seen))
    outs = [ask(demo, q) for q in QUESTIONS]
    mds = [o["answer_markdown"] for o in outs]
    assert len(set(mds)) == 3
    for o in outs:
        assert o["composer"]["topic"] == "llm_markdown" and "ai_notice" not in o and o["status"] == "answered"
        assert "Bid leveling's award readiness is" not in o["answer_markdown"] and "### Why" not in o["answer_markdown"]
        assert [s["id"] for s in o["sources"]] == ["S1"] and o["citations"][0]["quote"]
        assert o["followups"][0] == "What is Vendor B's warranty?"
    risks, compare, ready = mds
    assert re.search(r"^1\. \*\*Vendor C's price is valid for 30 days\*\*", risks, re.M) and "| Supplier |" not in risks
    assert "| Supplier | Quoted price | Delivery | Source |" in compare and "| Vendor C | INR 4,00,00,000 | 62 weeks | [S1] |" in compare
    assert ready.startswith("The award readiness is NOT READY [S1].")


def test_every_saved_result_is_in_the_context(demo):
    seen: list[Any] = []
    router.set_transport(_fake(seen))
    ask(demo, "What is the award readiness status?")
    msgs = next(m for n, _, m in seen if n == "AskMarkdown")
    sys_text = _system(msgs)
    for fact in ("warranty 12 months", "Award readiness: NOT READY", "Vendor trust label for Vendor B", "submittal overall verdict",
                 "Delivery risk for SWG-01"):
        assert fact in sys_text, fact
    assert 'file="saved result Bid leveling"' in sys_text


def test_chat_history_reaches_the_model(demo):
    seen: list[Any] = []
    router.set_transport(_fake(seen))
    ask(demo, "What is the award readiness status?", history={"summary": "", "turns": [{"role": "user", "text": "Tell me about Vendor B"}]})
    task = next(m for n, _, m in seen if n == "AskMarkdown")[-1]["content"]
    assert "user: Tell me about Vendor B" in task


def test_lines_that_fail_a_check_are_removed_and_counted(demo):
    def answer(messages):
        a3 = _sid(messages, A_QUOTE)
        return {"answer_markdown": (f"Vendor C quoted INR 4,00,00,000 [{a3}, S99]. Vendor A quoted INR 4,20,00,000 [{a3}].\n\n"
                                    f"- Vendor B quoted INR 3,90,00,000 [{a3}]\n- Vendor B is cheaper by INR 7,77,000 [{a3}]\n"
                                    f"- We have awarded the package to Vendor C [{a3}]\n- Vendor C delivers in 62 weeks [{a3}]"),
                "abstain": False, "follow_ups": []}

    router.set_transport(_fake([], answer))
    o = ask(demo, "What did each vendor quote?")
    md = o["answer_markdown"]
    assert o["status"] == "partially_verified" and o["grounding_report"]["removed"] == 2
    assert "7,77,000" not in md and "awarded" not in md and "S99" not in md and "[S2]" not in md
    assert "Vendor C quoted INR 4,00,00,000 [S1]." in md and "- Vendor C delivers in 62 weeks [S1]" in md
    reasons = [r["reason"] for r in o["grounding_report"]["removed_lines"]]
    assert any("number" in r for r in reasons) and "award or approval wording" in reasons


def test_an_answer_that_mostly_fails_falls_back_to_the_labelled_summary(demo):
    def answer(messages):
        return {"answer_markdown": "Vendor C quoted INR 1,11,11,111 [S1].\n\n- Vendor A quoted INR 2,22,22,222 [S1]", "abstain": False}

    router.set_transport(_fake([], answer))
    o = ask(demo, "What did each vendor quote?")
    assert o["ai_notice"] == ask_llm.UNVERIFIED_NOTICE and o["grounding_report"]["generator"] == "extractive"
    assert o["llm_call_ids"] and "1,11,11,111" not in o["answer_markdown"]


def test_model_off_shows_the_labelled_summary(demo, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "off")
    o = ask(demo, "What is the award readiness status?")
    assert o["ai_notice"] == ask_llm.FALLBACK_NOTICE and o["technical"]["model"] == "extractive (no LLM)" and o["answer_markdown"]


def test_model_failure_shows_the_labelled_summary(demo):
    def t(model, messages, rm, params):
        if rm.__name__ == "QueryRewrite":
            return {"queries": []}, Usage()
        raise RuntimeError("provider down")

    router.set_transport(t)
    o = ask(demo, "What is the award readiness status?")
    assert o["ai_notice"] == ask_llm.FALLBACK_NOTICE and o["technical"]["model"] == "extractive (no LLM)"


def test_model_abstention_is_shown_plainly(demo):
    router.set_transport(_fake([], lambda m: {"answer_markdown": "", "abstain": True, "abstain_reason": "No GST details in the bids."}))
    o = ask(demo, "What is the GST rate in each bid?")
    assert o["abstain"] and "No GST details in the bids." in o["answer_markdown"] and "ai_notice" not in o


def test_costs_are_recorded_for_each_call(demo, monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.models import LlmCall

    monkeypatch.setenv("LLM_MODEL_JUDGE", "openai/gpt-4.1-mini")
    monkeypatch.setenv("LLM_MODEL_FAST", "openai/gpt-4.1-mini")
    get_settings.cache_clear()
    router.set_transport(_fake([]))
    o = ask(demo, "Compare the three bids side by side.")
    t = o["technical"]
    assert t["model"] == "openai/gpt-4.1-mini" and t["cost_known"]
    assert t["cost_usd"] == pytest.approx((1000 * 0.40 + 200 * 1.60 + 40 * 0.40 + 10 * 1.60) / 1e6)
    ids = set(o["llm_call_ids"])
    rows: list[Any] = []
    for _ in range(40):                                    # SQLite rows are written by a helper thread
        with sessionmaker(get_engine())() as s:
            rows = list(s.scalars(select(LlmCall).where(LlmCall.id.in_(ids))))
        if len(rows) == len(ids):
            break
        time.sleep(0.05)
    assert {r.purpose for r in rows} == {"ask.answer", "ask.rewrite_query"}
    assert next(r for r in rows if r.purpose == "ask.answer").cost_usd == pytest.approx(0.00072)


# ------------------------------------------------------------------ the checks on their own
def _ctx() -> list[ask_llm.Block]:
    return [ask_llm.Block("S1", "record", "saved result Bid leveling", "Vendor A quoted INR 4,20,00,000.\nVendor A delivery 64 weeks."),
            ask_llm.Block("S2", "record", "saved result Vendor trust", "Vendor A trust label: VERIFIED (82% of checks completed).")]


def test_a_table_whose_rows_all_fail_loses_its_header():
    md = "Two vendors replied [S1].\n\n| Vendor | Price |\n|---|---|\n| Vendor X | INR 9,99,99,999 [S1] |\n\nDone [S1]."
    res = ask_llm.check_markdown(md, _ctx())
    assert "| Vendor |" not in res.markdown and "|---" not in res.markdown and len(res.removed) == 1


def test_numbers_must_be_in_the_cited_source():
    by_id = {b.sid: b for b in _ctx()}
    corpus = "\n".join(b.text for b in _ctx())
    assert ask_llm.unit_problem("Vendor A is VERIFIED with 82% of checks [S2].", by_id, corpus) is None
    assert "number" in (ask_llm.unit_problem("Vendor A delivers in 64 weeks [S2].", by_id, corpus) or "")
    assert ask_llm.unit_problem("1. Vendor A delivers in 64 weeks [S1].", by_id, corpus) is None   # the list marker is not a number
    assert ask_llm.unit_problem("Vendor A offers model XJ-9000 [S1].", by_id, corpus) is not None      # invented code


def test_citations_are_split_and_renumbered_in_order_of_use():
    md, order = ask_llm.renumber(ask_llm.normalise_tags("B [S7]. A [S3, S7]."))
    assert md == "B [S1]. A [S2][S1]." and order == ["S7", "S3"]


def test_blank_lines_between_list_items_are_removed():
    md = "Bottom line [S1].\n\n1. **One** - a [S1].\n\n2. **Two** - b [S1].\n\n- x [S1]\n\n- y [S1]"
    assert ask_llm.check_markdown(md, _ctx()).markdown == "Bottom line [S1].\n\n1. **One** - a [S1].\n2. **Two** - b [S1].\n- x [S1]\n- y [S1]"


def test_a_wrong_or_missing_citation_is_repaired_and_recorded():
    ctx = [ask_llm.Block("S1", "record", "saved result Vendor trust", "Vendor C trust label: VERIFIED (82% of checks completed)."),
           ask_llm.Block("S2", "record", "saved result Bid leveling", "Award readiness: NOT READY. Confirm whether the price includes GST.")]
    res = ask_llm.check_markdown("The award readiness is NOT READY [S1]. Confirm whether the price includes GST.", ctx)
    assert res.markdown == "The award readiness is NOT READY [S2]. Confirm whether the price includes GST [S2]."
    assert len(res.repaired) == 2 and res.repaired[0]["cited"] == ["S1"]
    table = ask_llm.check_markdown("| Item | Status |\n|---|---|\n| Award readiness | NOT READY |", ctx).markdown
    assert table.endswith("| Award readiness | NOT READY [S2] |")
