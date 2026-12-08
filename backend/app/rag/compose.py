"""Long-answer composer (spec 10, workstream C): turns a verified Ask answer into a structured markdown answer.

Works with the LLM off. For a recognised topic (bids, submittal, schedule, watch, trust, alternatives, overview) it
builds a plan from the decision records and document lines (`compose_topics.py`): a short direct answer, why, a
table when comparing, key numbers, risks, a recommended next step and citations, plus three follow-up questions.
Every statement is kept only when `compose_facts.statement_ok` accepts it (quote matches its source, every number
occurs in the cited quote, no award or approval wording). The existing fields of the answer payload are unchanged;
this module adds `answer_markdown`, `followups`, `sections` and `citations`.

Without a recognised topic the base answer is kept and wrapped (short answer, where it comes from, follow-ups).
Refusals and abstentions get a helpful markdown body too, but never new facts."""
from __future__ import annotations

import logging
import re
from typing import Any

from app.rag.compose_facts import Citations, Statement, source_label, statement_ok
from app.rag.compose_model import ProjectModel, build_model, label, lead_time
from app.rag.compose_plan import Plan, Table, compare_question, flags_of
from app.rag.compose_topics import plan_for
from app.trust.numbers import numbers_in

log = logging.getLogger(__name__)
HARD_ABSTAIN = {"unknown_entity", "unsupported_language"}
MAX_QUOTE = 240
MAX_DIRECT, MAX_ITEMS, MAX_NEXT, MAX_EVIDENCE, MAX_SOURCES = 4, 5, 5, 3, 10
N_FOLLOWUPS = 3
_LABELS = re.compile(r"\[[^\]]*\]")


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def _tag(st: Statement, cites: Citations) -> str:
    by_id = {s["id"]: s for s in cites.sources}
    labels = list(dict.fromkeys(source_label(by_id[i]) for i in st.ids))
    return " ".join(f"[{x}]" for x in labels)


def _keep(sts: list[Statement]) -> list[Statement]:
    return [s for s in sts if statement_ok(s)]


def _clean_plan(plan: Plan) -> Plan:
    """Drop every statement the verifier rejects; a table keeps only verified rows."""
    plan.direct, plan.why, plan.numbers = _keep(plan.direct)[:MAX_DIRECT], _keep(plan.why)[:MAX_ITEMS], _keep(plan.numbers)[:MAX_ITEMS]
    plan.risks, plan.nxt, plan.evidence = _keep(plan.risks)[:MAX_ITEMS], _keep(plan.nxt)[:MAX_NEXT], _keep(plan.evidence)[:MAX_EVIDENCE]
    if plan.table:
        plan.table.rows = _keep(plan.table.rows)
        if len(plan.table.rows) < 1:
            plan.table = None
    return plan


def _bullets(title: str, kind: str, sts: list[Statement], cites: Citations, sections: list[dict[str, str]]) -> list[str]:
    if not sts:
        return []
    sections.append({"title": title, "kind": kind})
    return [f"### {title}", *[f"- {s.text} {_tag(s, cites)}".rstrip() for s in sts], ""]


def _table_lines(t: Table, cites: Citations, sections: list[dict[str, str]]) -> list[str]:
    sections.append({"title": t.title, "kind": "table"})
    out = [f"### {t.title}", "| " + " | ".join([*map(_cell, t.headers), "Sources"]) + " |", "|" + "---|" * (len(t.headers) + 1)]
    for r in t.rows:
        cells = (r.cells or [r.text])[: len(t.headers)]
        cells += [""] * (len(t.headers) - len(cells))
        out.append("| " + " | ".join([*map(_cell, cells), _tag(r, cites)]) + " |")
    return [*out, ""]


def _unknown_codes(idx: Any, question: str) -> list[str]:
    """Identifiers in the question (ISO 14001, XQ-9981 ...) that occur nowhere in the project: the fact is absent."""
    corpus = getattr(idx, "corpus_lower", "")
    return [c for c in re.findall(r"\b[A-Za-z]*\d[\w./-]*", question) if c.lower().strip(".,;:") not in corpus]


def _clip(quote: str) -> str:
    """A quote shortened at a word boundary (so no number is cut in half)."""
    q = " ".join(quote.split())
    return q if len(q) <= MAX_QUOTE else q[:MAX_QUOTE].rsplit(" ", 1)[0] + " ..."


def _sources_lines(cites: Citations, sections: list[dict[str, str]]) -> list[str]:
    if not cites.sources:
        return []
    sections.append({"title": "Sources", "kind": "sources"})
    out = ["### Sources"]
    for s in cites.sources[:MAX_SOURCES]:
        q = str(s.get("quote", "")).strip().replace("\n", " ")
        q = q if len(q) <= MAX_QUOTE else q[:MAX_QUOTE].rsplit(" ", 1)[0] + " ..."
        out.append(f"- [{source_label(s)}] \"{q}\"")
    if len(cites.sources) > MAX_SOURCES:
        out.append("- More sources are listed in the citation panel.")
    return [*out, ""]


def _followup_lines(followups: list[str], sections: list[dict[str, str]]) -> list[str]:
    sections.append({"title": "You could also ask", "kind": "followups"})
    return ["### You could also ask", *[f"- {f}" for f in followups], ""]


def default_followups(pm: ProjectModel) -> list[str]:
    out: list[str] = []
    if pm.vendors:
        out += [compare_question(len(pm.vendors)), "What is the award readiness status?"]
    if pm.agent("A4"):
        out.append("What is the status of the submittal?")
    if pm.agent("A7"):
        lt = lead_time(pm)
        out.append(f"What is the delivery risk for {lt[0]['item']}?" if lt else "What is the delivery risk?")
    if pm.agent("A8"):
        out.append("Which alternative meets all of the requirements?")
    return out + ["Summarise the project in a few lines.", "What are the main risks before awarding?", "What should I do next on this package?"]


def pick_followups(question: str, preferred: list[str], pm: ProjectModel) -> list[str]:
    seen = {re.sub(r"\W+", " ", question.lower()).strip()}
    out: list[str] = []
    for f in [*preferred, *default_followups(pm)]:
        key = re.sub(r"\W+", " ", f.lower()).strip()
        if key not in seen:
            seen.add(key)
            out.append(f)
        if len(out) == N_FOLLOWUPS:
            break
    return out


def unsupported_numbers(markdown: str, quotes: list[str]) -> list[float]:
    """Numbers in the composed text (citation labels removed) that occur in none of the cited quotes."""
    allowed = [m for q in quotes for m in numbers_in(q)]
    body = _LABELS.sub("", markdown)
    return [n for n in numbers_in(body) if not any(abs(n - m) <= max(1e-6, 0.006 * abs(m)) for m in allowed)]


# ------------------------------------------------------------------------------------------------ entry points
def _render(plan: Plan, cites: Citations, followups: list[str]) -> tuple[str, list[dict[str, str]]]:
    sections: list[dict[str, str]] = [{"title": "Answer", "kind": "direct"}]
    lines = [" ".join(f"{s.text} {_tag(s, cites)}".rstrip() for s in plan.direct), ""]
    lines += _bullets("Why", "why", plan.why, cites, sections)
    if plan.table:
        lines += _table_lines(plan.table, cites, sections)
    lines += _bullets("Key numbers", "numbers", plan.numbers, cites, sections)
    lines += _bullets("Risks and watch-outs", "risks", plan.risks, cites, sections)
    lines += _bullets("Recommended next step", "next", plan.nxt, cites, sections)
    if plan.guidance:
        lines += [f"_{plan.guidance}_", ""]
    lines += _bullets("What the documents say", "evidence", plan.evidence, cites, sections)
    lines += _sources_lines(cites, sections)
    lines += _followup_lines(followups, sections)
    return "\n".join(lines).strip() + "\n", sections


def _all(plan: Plan) -> list[Statement]:
    rows = plan.table.rows if plan.table else []
    return [*plan.direct, *plan.why, *rows, *plan.numbers, *plan.risks, *plan.nxt, *plan.evidence]


def _apply_plan(out: dict[str, Any], question: str, plan: Plan, pm: ProjectModel, hits: list[dict[str, Any]]) -> dict[str, Any]:
    cites = Citations([], prefix="C")
    for s in _all(plan):
        cites.cite(s)
    followups = pick_followups(question, plan.followups, pm)
    md, sections = _render(plan, cites, followups)
    quotes = [str(s.get("quote", "")) for s in cites.sources]
    bad = unsupported_numbers(md, quotes)
    if bad:  # defence in depth: never show a number that is not in a cited quote
        log.error("composer produced unsupported numbers %s for question %r; falling back to the short answer", bad, question)
        log.debug("composed markdown rejected: %s", md)
        return out
    out = out | {"answer_markdown": md, "followups": followups, "sections": sections, "citations": cites.citations(),
                 "composer": {"topic": plan.topic, "statements": len(_all(plan)), "numbers_checked": True}}
    if out.get("abstain") and _weak_abstain(out, question):
        out = _override_abstain(out, plan, hits)
    return out


OPEN_QUESTION_FLAGS = {"status", "risk", "next", "why", "compare"}


def _weak_abstain(out: dict[str, Any], question: str) -> bool:
    """May this abstention be replaced by a composed answer? "Found nothing" abstentions may. A "not stated" abstention is a
    deliberate answer to a question for one specific value (a number, a level, a model), so it stays; but when the question
    is open (status, risks, why, next step, comparison) the "not stated" line was only the nearest text, not the answer."""
    reason = str(out.get("abstain_reason") or "")
    if reason.startswith("I couldn't find") or reason == "verification_failed":
        return True
    return reason == "This is not stated in your documents." and bool(flags_of(question) & OPEN_QUESTION_FLAGS)


def _override_abstain(out: dict[str, Any], plan: Plan, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """The base extractive step found nothing but the composer found verified evidence for a recognised topic."""
    from app.rag.answer import _confidence

    src = Citations([], prefix="S")
    claims = []
    for s in plan.direct:
        src.cite(s)
        claims.append({"text": s.text, "source_ids": list(s.ids), "quote": s.facts[0].quote})
    answer = " ".join(f"{c['text']} {''.join(f'[{i}]' for i in c['source_ids'])}" for c in claims)
    kept = len(claims)
    return {k: v for k, v in out.items() if k not in ("abstain_reason",)} | {
        "answer": answer, "abstain": False, "claims": claims, "sources": src.sources, "status": "answered",
        "confidence": _confidence(kept, kept, hits, "rules"),
        "grounding_report": {"status": f"All {kept} facts checked", "claims_checked": kept, "removed": 0, "generator": "composer"}}


def _wrap_base(out: dict[str, Any], question: str, pm: ProjectModel) -> dict[str, Any]:
    """No recognised topic: keep the base answer and present it in the same structure."""
    followups = pick_followups(question, [], pm)
    sections: list[dict[str, str]] = []
    lines: list[str] = []
    if out.get("abstain") or out.get("refused_action"):
        title = "I can't do that from chat" if out.get("refused_action") else "I couldn't find this in your project"
        sections.append({"title": title, "kind": "refusal" if out.get("refused_action") else "abstain"})
        lines += [f"### {title}", str(out.get("answer", "")), ""]
        if out.get("refused_action"):
            sections.append({"title": "What you can do", "kind": "next"})
            lines += ["### What you can do",
                "- Use the Confirm award or Choose another vendor button on the comparison screen; the reason you give is recorded.",
                      "- Ask me why a vendor is recommended or what is missing from a bid, and I will cite the documents.", ""]
        else:
            sections.append({"title": "What is in this project", "kind": "context"})
            names = [label(v.name) for v in pm.vendors]
            files = sorted({str(c.meta.get("filename")) for c in pm.docs if c.meta.get("filename")})
            lines += ["### What is in this project"]
            lines += [f"- Vendors: {', '.join(names)}"] if names else []
            lines += [f"- Documents: {', '.join(files[:8])}"] if files else []
            lines += ["- Results from Intake, Vendor trust, Bid leveling, Submittal check, Lead time, Global watch, Delivery risk and Alternatives",
                ""]
    else:
        sections.append({"title": "Answer", "kind": "direct"})
        lines += [str(out.get("answer", "")), ""]
        srcs = out.get("sources") or []
        if srcs:
            sections.append({"title": "Sources", "kind": "sources"})
            lines += ["### Sources"] + [f"- [{source_label(s)}] \"{_clip(str(s.get('quote', '')))}\"" for s in srcs] + [""]
    lines += _followup_lines(followups, sections)
    cites = Citations(out.get("sources") or [], prefix="S").citations() if out.get("sources") else []
    return out | {"answer_markdown": "\n".join(lines).strip() + "\n", "followups": followups, "sections": sections, "citations": cites}


LLM_SECTIONS = (("why", "Why"), ("table", "Comparison"), ("numbers", "Key numbers"), ("risk", "Risks and watch-outs"), ("next",
    "Recommended next step"))


def _llm_labels(out: dict[str, Any], ids: list[str]) -> str:
    by_id = {s["id"]: s for s in out.get("sources") or []}
    return " ".join(f"[{x}]" for x in dict.fromkeys(source_label(by_id[i]) for i in ids if i in by_id))


def _from_llm(out: dict[str, Any], question: str, pm: ProjectModel) -> dict[str, Any]:
    """A provider answer written with ask.answer v1.1: its verified claims arranged by section (no new facts)."""
    claims = out.get("claims") or []
    sections: list[dict[str, str]] = [{"title": "Answer", "kind": "direct"}]
    direct = [c for c in claims if c.get("section", "answer") == "answer"] or claims[:1]
    lines = [" ".join(f"{c['text']} {_llm_labels(out, c['source_ids'])}".rstrip() for c in direct), ""]
    for kind, title in LLM_SECTIONS:
        group = [c for c in claims if c.get("section") == kind]
        if not group:
            continue
        sections.append({"title": title, "kind": "table" if kind == "table" else kind})
        lines.append(f"### {title}")
        if kind == "table" and out.get("table_headers"):
            heads = [_cell(h) for h in out["table_headers"]]
            lines += ["| " + " | ".join([*heads, "Sources"]) + " |", "|" + "---|" * (len(heads) + 1)]
            for c in group:
                cells = [_cell(x.strip()) for x in c["text"].split("|")][: len(heads)]
                cells += [""] * (len(heads) - len(cells))
                lines.append("| " + " | ".join([*cells, _llm_labels(out, c["source_ids"])]) + " |")
        else:
            lines += [f"- {c['text']} {_llm_labels(out, c['source_ids'])}".rstrip() for c in group]
        lines.append("")
    followups = pick_followups(question, [str(f) for f in out.get("follow_ups") or []], pm)
    srcs = Citations(out.get("sources") or [], prefix="S")
    lines += _sources_lines(srcs, sections) + _followup_lines(followups, sections)
    return out | {"answer_markdown": "\n".join(lines).strip() + "\n", "followups": followups, "sections": sections, "citations": srcs.citations(),
                  "composer": {"topic": "llm", "statements": len(claims), "numbers_checked": True}}


def _from_llm_markdown(out: dict[str, Any], question: str, pm: ProjectModel) -> dict[str, Any]:
    """A checked ask.answer v2 answer is shown as the model wrote it (never replaced by a template); this only adds the
    follow-up questions and the citation list."""
    followups = pick_followups(question, [str(f) for f in out.get("follow_ups") or []], pm)
    srcs = Citations(out.get("sources") or [], prefix="S")
    kind = "abstain" if out.get("abstain") else "direct"
    return out | {"answer_markdown": str(out.get("answer", "")).strip() + "\n", "followups": followups,
                  "sections": [{"title": "Answer", "kind": kind}], "citations": srcs.citations(),
                  "composer": {"topic": "llm_markdown", "statements": len(out.get("claims") or []), "numbers_checked": True}}


def compose_answer(idx: Any, question: str, out: dict[str, Any], hits: list[dict[str, Any]], absent: list[str],
                   scope: dict[str, Any] | None = None) -> dict[str, Any]:
    """Add the composed fields to a finished Ask payload. Never raises: on any internal error the payload is returned with a plain
    markdown body and the error is logged."""
    try:
        from app.rag.ask import _in_scope

        pm = build_model([c for c in idx.chunks if _in_scope(c, scope)])
        if (out.get("grounding_report") or {}).get("generator") == "llm_markdown" and out.get("status") != "refused_output":
            return _from_llm_markdown(out, question, pm)
        hard =out.get("refused_action") or out.get("status") == "refused_output" or out.get("abstain_reason") in HARD_ABSTAIN
        hard = hard or (out.get("abstain") and not _weak_abstain(out, question))
        llm_sections = (out.get("grounding_report") or {}).get("generator") == "llm" and any(
            c.get("section", "answer") != "answer" for c in out.get("claims") or [])
        if llm_sections and not out.get("abstain"):
            return _from_llm(out, question, pm)
        if not hard and not (out.get("abstain") and (absent or _unknown_codes(idx, question))):
            plan = plan_for(question, pm)
            if plan is not None:
                plan = _clean_plan(plan)
                if plan.direct:
                    return _apply_plan(out, question, plan, pm, hits)
        return _wrap_base(out, question, pm)
    except Exception:  # noqa: BLE001 - composing is an add-on; the verified base answer must always be returned
        log.exception("answer composer failed for question %r", question)
        return out | {"answer_markdown": str(out.get("answer", "")), "followups": [], "sections": [], "citations": []}


def decorate_early(idx: Any, question: str, out: dict[str, Any], scope: dict[str, Any] | None = None) -> dict[str, Any]:
    """Refusals and abstentions that return before retrieval get the same extra fields."""
    return compose_answer(idx, question, out, [], [], scope)
