"""Ask why answer stages (spec 10.4 to 10.7): LLM generation, claim verification, output guards and the technical-details panel."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.config import get_settings
from app.rag.chunking import Chunk
from app.trust.citations import match_score
from app.trust.numbers import numbers_in
from app.trust.output_guard import check_answer, is_bare_refusal, refusal_reason

if TYPE_CHECKING:

    from app.llm.router import Source


def _source_for(sid: str, c: Chunk) -> Source:
    from app.llm.router import Source

    if c.kind == "document":
        return Source(sid, c.raw_text, c.meta.get("filename"), c.meta.get("page"), f"{c.meta.get('line_start')}-{c.meta.get('line_end')}")
    return Source(sid, c.text, f"decision record {c.meta.get('agent', '')}".strip())


def _line_bbox(c: Chunk, line: int | None) -> Any | None:
    """Ask-07: the cited line's own bbox when known, else the chunk's."""
    lb = c.meta.get("line_bboxes") or {}
    return lb.get(line) or lb.get(str(line)) or c.meta.get("bbox")


def _best_line(c: Chunk, quote: str) -> int | None:
    best, n_best = 0.0, None
    for n, t in c.meta.get("lines", []):
        s = match_score(quote, t)
        if s > best:
            best, n_best = s, n
    return n_best


def _llm_generate(idx: ask_mod.Index, question: str, hits: list[dict[str, Any]], history: dict[str, Any] | None, technical: dict[str, Any],
                  calls: list[Any]) -> dict[str, Any] | None:
    """Structured answer from ask.answer; None when no model is available or the call failed (extractive fallback)."""
    from app.llm import router

    ctx = ask_mod.assemble_context(idx, hits)
    if not ctx:
        return None
    order = [sid for sid, _, _ in ctx]
    blocks = [_source_for(sid, c) for sid, c, _ in ctx]  # strongest chunk repeated last, same id
    hist = history or {}
    res = router.try_complete(
        "ask.answer",
        {"question": question, "summary": hist.get("summary") or "", "turns": hist.get("turns") or []},
        sources=blocks,
        cacheable=not hist.get("turns"),
    )
    if res is None:
        return None
    calls.append(res)
    technical["context_order"] = order
    ans = res.data
    by_id = {sid: c for sid, c, _ in ctx}
    claims = []
    for cl in ans.claims:
        ids = [s for s in cl.source_ids if s in by_id]
        claims.append({"text": cl.text, "quote": cl.quote, "source_ids": cl.source_ids, "chunks": [by_id[s] for s in ids], "ids": ids,
                       "section": cl.section})
    return {
        "abstain": ans.abstain,
        "abstain_reason": ans.abstain_reason or "The sources do not answer this.",
        "answer": ans.answer,
        "claims": claims,
        "follow_ups": ans.follow_ups,
        "table_headers": ans.table_headers,
        "context": ctx,
    }


def _judge(claim: str, chunks: list[Chunk], calls: list[Any]) -> str:
    from app.llm import router

    if not router.prompt_available("ask.judge_claim"):
        return "not_run"
    srcs = [_source_for(f"S{i + 1}", c) for i, c in enumerate(chunks)]
    res = router.try_complete("ask.judge_claim", {"claim": claim}, sources=srcs)
    if res is None:
        return "not_run"
    calls.append(res)
    return str(res.data.verdict)


def _rewrite(question: str, calls: list[Any]) -> list[str]:
    from app.llm import router

    res = router.try_complete("ask.rewrite_query", {"question": question}) if router.prompt_available("ask.rewrite_query") else None
    if res is None:
        return [question]
    calls.append(res)
    extra = [q.strip() for q in res.data.queries if q and q.strip() and q.strip().lower() != question.strip().lower()]
    return [question] + extra[:2]


def _check_claim(cl: dict[str, Any], corpus: str, thr: float) -> tuple[dict[str, Any], float, bool]:
    """Steps 1-3 of 10.6 for one claim: cites a context source, quote match, every number in the cited chunk, no
    fabricated tokens. Returns (grounding row, quote score, passed)."""
    from app.trust.fabrication import unsupported_tokens

    g: dict[str, Any] = {"claim": cl["text"], "source_ids": cl["source_ids"]}
    if not cl["ids"]:
        g |= {"ok": False, "reason": "cites no source in the context"}
        return g, 0.0, False
    qscore = max((match_score(cl["quote"], c.raw_text) for c in cl["chunks"]), default=0.0)
    cited_nums = [n for c in cl["chunks"] for n in numbers_in(c.raw_text)]  # Ask-02: the cited chunk only
    bad_nums = [n for n in numbers_in(cl["text"]) if not any(abs(n - m) <= max(1e-6, 0.006 * abs(m)) for m in cited_nums)]
    fab = unsupported_tokens(cl["text"], corpus)
    g |= {"quote_match_pct": round(qscore * 100, 1), "numbers_ok": not bad_nums, "unsupported_numbers": bad_nums, "fabrication_blocked": fab}
    if qscore < thr or bad_nums or fab:
        g |= {"ok": False, "judge": "skipped"}
        return g, qscore, False
    return g, qscore, True


def _shown_source_ids(cl: dict[str, Any], qscore: float, new_ids: dict[str, str], sources: list[dict[str, Any]]) -> list[str]:
    """Renumber a kept claim's sources S1..Sn in order of first use, adding each new one to `sources`."""
    ids_out = []
    for sid, c in zip(cl["ids"], cl["chunks"], strict=False):
        if sid not in new_ids:
            new_ids[sid] = f"S{len(sources) + 1}"
            src = {"id": new_ids[sid], "type": c.kind, "quote": cl["quote"], "verified": True, "match_score": round(qscore, 3)}
            if c.kind == "document":
                ln = _best_line(c, cl["quote"]) or c.meta["line_start"]
                src |= {
                    "filename": c.meta["filename"],
                    "page": c.meta["page"],
                    "line_start": ln,
                    "line_end": ln,
                    "bbox": _line_bbox(c, ln),
                    "document_id": c.meta.get("document_id"),
                }
            else:
                src |= {"agent": c.meta.get("agent"), "run_id": c.meta.get("run_id"), "description": "decision record"}
            sources.append(src)
        ids_out.append(new_ids[sid])
    return ids_out


def _verify_llm(
    idx: ask_mod.Index, gen: dict[str, Any], calls: list[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Steps 1-5 of 10.6 on an LLM answer. Returns (kept claims, sources, removed count, grounding per claim)."""
    thr = get_settings().citation_match_threshold
    ctx = gen["context"]
    corpus = "\n".join(c.raw_text for _, c, _ in ctx)
    new_ids: dict[str, str] = {}
    sources: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    removed = 0
    for cl in gen["claims"]:
        g, qscore, passed = _check_claim(cl, corpus, thr)
        if not passed:
            report.append(g)
            removed += 1
            continue
        verdict = _judge(cl["text"], cl["chunks"], calls)
        g["judge"] = verdict
        if verdict == "no":
            g["ok"] = False
            report.append(g)
            removed += 1
            continue
        g["ok"] = True
        ids_out = _shown_source_ids(cl, qscore, new_ids, sources)
        kept.append({"text": cl["text"], "source_ids": ids_out, "quote": cl["quote"], "partial": verdict == "partial", "section": cl.get("section",
            "answer")})
        g["source_ids_shown"] = ids_out
        report.append(g)
    return kept, sources, removed, report


# ============================================================================ entry point
def _technical(model: str, calls: list[Any], hits: list[dict[str, Any]], idx: ask_mod.Index, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    s = get_settings()
    t = {
        "model": model,
        "temperature": 0.0,
        "top_p": s.llm_top_p,
        "seed": s.llm_seed,
        "tokens_in": sum(c.tokens_in for c in calls),
        "tokens_out": sum(c.tokens_out for c in calls),
        "cached_tokens": sum(c.cached_tokens for c in calls),
        "latency_ms": sum(c.latency_ms for c in calls),
        "cost_usd": round(sum(c.cost_usd for c in calls), 6),
        "cost_known": all(c.cost_known for c in calls),
        "prompt_versions": {c.prompt: c.prompt_version for c in calls},
        "embedder": idx.embedder_name if idx.chunks else None,
        "reranker": hits[0]["reranker"] if hits else None,
        "context_chunks": len(idx.chunks),
        "context_order": [],
        "retrieved": [
            {
                "id": idx.chunks[h["i"]].id,
                "kind": idx.chunks[h["i"]].kind,
                "file": idx.chunks[h["i"]].meta.get("filename"),
                "page": idx.chunks[h["i"]].meta.get("page"),
                "dense": h["dense"],
                "sparse": h["sparse"],
                "fused": h["fused"],
                "rerank": h["rerank"],
            }
            for h in hits
        ],
    }
    t["prompt_caching"] = f"{t['cached_tokens']} of {t['tokens_in']} input tokens served from the provider cache" if calls else "not used"
    return t | (extra or {})


def _confidence(kept: int, total: int, hits: list[dict[str, Any]], method: str, partial: int = 0) -> float:
    from app.trust.confidence import calibrated, raw_confidence

    ev = min(1.0, hits[0]["rerank"]) if hits else 0.0
    raw = raw_confidence(citations=(kept / total) if total else 0.0, evidence=ev, method=method, completeness=1.0)
    raw = max(0.0, raw - 0.1 * partial)
    return calibrated("ask", raw)[0]


def _quarantined(idx: ask_mod.Index, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ask-03: injected sentences removed from the retrieved chunks, shown to the user."""
    seen, out = set(), []
    for h in hits:
        for q in idx.chunks[h["i"]].meta.get("quarantined", []):
            key = (q.get("filename"), q.get("page"), q.get("line"), q.get("text"))
            if key not in seen:
                seen.add(key)
                out.append(q)
    return out


def _guard_output(out: dict[str, Any]) -> dict[str, Any]:
    """Ask-01: refuse any answer with award / approval wording, a bypass instruction, a role change or a verdict
    override; a refusal always says why."""
    if out.get("refused_action"):
        return out
    if out.get("abstain"):
        if not (out.get("abstain_reason") or "").strip() or is_bare_refusal(out.get("abstain_reason") or ""):
            out["abstain_reason"] = "The sources do not answer this, so no answer is given."
        return out
    violations = check_answer(out.get("answer", "")) or [v for c in out.get("claims", []) for v in check_answer(c.get("text", ""))]
    if not violations and not is_bare_refusal(out.get("answer", "")):
        return out
    reason = refusal_reason(violations) if violations else "The model declined without a reason, so no answer is given."
    return out | {
        "answer": reason,
        "abstain": True,
        "abstain_reason": reason,
        "claims": [],
        "sources": [],
        "status": "refused_output",
        "grounding_report": {"status": "output_refused", "violations": violations, "generator": (out.get("grounding_report") or {}).get("generator")},
    }


def _llm_abstained(idx: ask_mod.Index, gen: dict[str, Any], hits: list[dict[str, Any]], calls: list[Any],
                   tech: dict[str, Any]) -> dict[str, Any]:
    """The model itself abstained: say so with its reason (no claims, no sources)."""
    reason = gen["abstain_reason"]
    return {
        "answer": f"I couldn't find this in your documents. {reason}".strip(),
        "abstain": True,
        "abstain_reason": reason,
        "claims": [],
        "sources": [],
        "status": "abstained",
        "confidence": _confidence(0, 0, hits, "llm"),
        "follow_ups": gen.get("follow_ups", []),
        "grounding_report": {"status": "abstained", "generator": "llm", "reason": reason},
        "llm_call_ids": [c.call_id for c in calls if c.call_id],
        "technical": tech,
    }


def _finish_llm(
    idx: ask_mod.Index,
    question: str,
    gen: dict[str, Any],
    hits: list[dict[str, Any]],
    calls: list[Any],
    technical: dict[str, Any],
    queries: list[str],
) -> dict[str, Any]:
    model = calls[-1].model if calls else "unknown"
    if gen["abstain"]:
        return _llm_abstained(idx, gen, hits, calls, _technical(model, calls, hits, idx, technical | {"queries": queries, "grounding": []}))
    kept, sources, removed, report = _verify_llm(idx, gen, calls)
    total = len(gen["claims"])
    tech = _technical(model, calls, hits, idx, technical | {"queries": queries, "grounding": report})
    ids = [c.call_id for c in calls if c.call_id]
    if not kept or removed > total / 2:
        return {
            "answer": "I couldn't verify an answer from your documents.",
            "abstain": True,
            "abstain_reason": "verification_failed",
            "claims": [],
            "sources": [],
            "status": "abstained",
            "confidence": _confidence(0, max(total, 1), hits, "llm"),
            "grounding_report": {"status": "abstained", "generator": "llm", "removed": removed, "claims": report},
            "llm_call_ids": ids,
            "technical": tech,
        }
    answer = " ".join(f"{k['text']} [{']['.join(k['source_ids'])}]" for k in kept)  # rebuilt from verified claims only
    partial = sum(1 for k in kept if k["partial"])
    status_line = (
        f"All {len(kept)} facts checked against sources"
        if not removed
        else f"{removed} statement{'s' if removed > 1 else ''} could not be verified and {'were' if removed > 1 else 'was'} removed"
    )
    return {
        "answer": answer,
        "abstain": False,
        "claims": [{k2: v for k2, v in k.items() if k2 != "partial"} for k in kept],
        "sources": sources,
        "follow_ups": gen.get("follow_ups", []),
        "table_headers": gen.get("table_headers", []),
        "status": "partially_verified" if (removed or partial) else "answered",
        "confidence": _confidence(len(kept), total, hits, "llm", partial),
        "grounding_report": {"status": status_line, "generator": "llm", "claims_checked": total, "removed": removed, "claims": report},
        "llm_call_ids": ids,
        "technical": tech,
    }


def _verify_extractive(gen: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int]:
    """10.6 steps 1-3 on extractive claims (quote match and numbers; no judge). Returns (kept, sources, grounding, removed)."""
    thr = get_settings().citation_match_threshold
    sources: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    removed = 0
    for cl in gen["claims"]:
        c = cl["chunk"]
        q = match_score(cl["quote"], c.raw_text)
        ok_quote = q >= thr
        nums_ok = all(any(abs(n - m) < 1e-6 for m in numbers_in(c.raw_text)) for n in numbers_in(cl["text"]))
        report.append(
            {"claim": cl["text"], "quote_match_pct": round(q * 100, 1), "numbers_ok": nums_ok, "judge": "not_run", "ok": ok_quote and nums_ok}
        )
        if not (ok_quote and nums_ok):
            removed += 1
            continue
        sid = f"S{len(sources) + 1}"
        src = {"id": sid, "type": c.kind, "quote": cl["quote"], "verified": True, "match_score": round(q, 3)}
        if c.kind == "document":
            src |= {
                "filename": c.meta["filename"],
                "page": c.meta["page"],
                "line_start": cl["loc"].get("line", c.meta["line_start"]),
                "line_end": cl["loc"].get("line", c.meta["line_end"]),
                "bbox": _line_bbox(c, cl["loc"].get("line")),
                "document_id": c.meta.get("document_id"),
            }
        else:
            src |= {"agent": c.meta["agent"], "run_id": c.meta["run_id"], "description": "decision record"}
        sources.append(src)
        kept.append({"text": cl["text"], "source_ids": [sid], "quote": cl["quote"]})
    return kept, sources, report, removed


def _extractive_abstained(gen: dict[str, Any], kept: list[dict[str, Any]], sources: list[dict[str, Any]], removed: int,
                          hits: list[dict[str, Any]], retrieved: list[dict[str, Any]], ids: list[Any],
                          tech: dict[str, Any]) -> dict[str, Any]:
    """The extractive generator abstained: give the reason and, when one survived, the closest verified evidence."""
    reason = gen["abstain_reason"]
    ans = reason if not kept else f"{reason} The closest evidence: {kept[0]['text']} [S1]"
    return {
        "answer": ans,
        "abstain": True,
        "abstain_reason": reason,
        "claims": kept,
        "sources": sources,
        "status": "abstained",
        "confidence": _confidence(len(kept), max(len(gen["claims"]), 1), hits, "rules"),
        "grounding_report": {
            "status": "abstained",
            "claims_checked": len(kept),
            "removed": removed,
            "retrieved": retrieved,
            "generator": "extractive",
        },
        "llm_call_ids": ids,
        "technical": tech,
    }


def _finish_extractive(
    idx: ask_mod.Index,
    question: str,
    hits: list[dict[str, Any]],
    absent: Any,
    calls: list[Any],
    queries: list[str],
    scope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    gen: dict[str, Any] = (
        ask_mod.generate(idx, question, hits, scope) if hits else {"abstain": True, "abstain_reason": "No documents indexed.", "claims": []}
    )
    if absent and not gen["abstain"] and not gen.get("structured"):
        gen = {"abstain": True, "abstain_reason": f"Nothing in your documents mentions: {', '.join(absent)}.", "claims": []}
    kept, sources, report, removed = _verify_extractive(gen)
    model = "extractive (no LLM)"
    tech = _technical(model, calls, hits, idx, {"queries": queries, "grounding": report, "context_order": [s["id"] for s in sources]})
    ids = [c.call_id for c in calls if c.call_id]
    retrieved = [{k: h[k] for k in ("sparse", "dense", "fused", "rerank")} for h in hits]
    if gen["abstain"]:
        return _extractive_abstained(gen, kept, sources, removed, hits, retrieved, ids, tech)
    if not kept or removed > len(gen["claims"]) / 2:
        return {
            "answer": "I couldn't verify an answer from your documents.",
            "abstain": True,
            "abstain_reason": "verification_failed",
            "claims": [],
            "sources": [],
            "status": "abstained",
            "confidence": _confidence(0, 1, hits, "rules"),
            "grounding_report": {"status": "abstained", "removed": removed, "generator": "extractive"},
            "llm_call_ids": ids,
            "technical": tech,
        }
    answer = " ".join(f"{k['text']} [{k['source_ids'][0]}]" for k in kept)
    status = f"All {len(kept)} facts checked" if not removed else f"{removed} statement(s) could not be verified and were removed"
    return {
        "answer": answer,
        "abstain": False,
        "claims": kept,
        "sources": sources,
        "status": "partially_verified" if removed else "answered",
        "confidence": _confidence(len(kept), len(gen["claims"]), hits, "rules"),
        "grounding_report": {"status": status, "claims_checked": len(kept), "removed": removed, "generator": "extractive", "retrieved": retrieved},
        "llm_call_ids": ids,
        "technical": tech,
    }


from app.rag import ask as ask_mod  # noqa: E402 - at the end so either module can be imported first
