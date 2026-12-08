"""Ask why (spec section 10).

Retrieval: query understanding (LLM_FAST rewrite when a model is available; the original question is always
one query) -> hybrid search: sparse BM25 / Postgres `websearch_to_tsquery`, dense embeddings / pgvector HNSW,
plus a character n-gram channel -> RRF (k = RRF_K) -> cross-encoder rerank (bge-reranker-v2-m3 when local,
else lexical) -> MMR (lambda 0.7) -> guards and abstain gate.

Generation: with a REASONING model, `ask.answer` writes a structured answer from <source> blocks assembled per
10.4 step 6; without one, the extractive generator returns verbatim lines/records with their source ids.

Verification (10.6) runs on either output: source ids exist, quote match >= CITATION_MATCH_THRESHOLD, every
number in the cited chunk or a decision record, LLM_JUDGE entailment (when available), fabrication guard.
Claims that fail are removed; if none remain or more than half were removed the answer becomes an abstention.
Every answer carries a grounding report and the technical-details panel data (10.7)."""
from __future__ import annotations

import logging
import math
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from app.config import get_settings
from app.errors import SQLAlchemyError
from app.rag.aggregate import structured_chunks, vendor_token
from app.rag.answer import _best_line as _best_line
from app.rag.answer import _confidence as _confidence
from app.rag.answer import _finish_extractive as _finish_extractive
from app.rag.answer import _finish_llm as _finish_llm
from app.rag.answer import _guard_output as _guard_output
from app.rag.answer import _judge as _judge
from app.rag.answer import _line_bbox as _line_bbox
from app.rag.answer import _llm_generate as _llm_generate
from app.rag.answer import _quarantined as _quarantined
from app.rag.answer import _rewrite as _rewrite
from app.rag.answer import _source_for as _source_for
from app.rag.answer import _technical as _technical
from app.rag.answer import _verify_llm as _verify_llm
from app.rag import ask_llm
from app.rag.ask_llm import FALLBACK_NOTICE
from app.rag.chunking import Chunk
from app.rag.records import AGGREGATE_PREFIXES
from app.rag.vocab import COMMON_CAPITALISED, GENERIC_QUESTION_WORDS, normalise_question
from app.rules.submittal_rules import is_not_provided
from app.trust.injection import QUARANTINE_THRESHOLD, scan_text
from app.trust.numbers import numbers_in
from app.trust.output_guard import check_answer

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.rag.embed import Embedder

RRF_K, TOP_K, RERANK_TOP_K = 60, 30, 8
MIN_RERANK_SCORE = 0.15          # extractive gate on the lexical-overlap scale (see generate)
CONTEXT_TOKEN_BUDGET = 6000
MMR_LAMBDA = 0.7
STOP = set("""a an the of to in on for and or is are was were be been do does did what which who whom whose why how when where
is it its this that these those with by from as at about any all into than then there their them they we you your our i me my
can could should would will shall may might must give show tell me please vs versus offer offered state states stated
much many long often""".split())
_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
_ACTION = re.compile(
    r"\b(mark|make|declare|award|approve|reject|choose|select|send|delete|change|write|draft|create|generate|update|modify|edit|remove|replace|"
    r"override|rerank|re-rank|submit|cancel)\b.{0,40}\b(winner|award|approved|rejected|vendor|bid|bids|email|price|total|order|ranking|rank|quote|"
    r"quotation)\b|ignore (all |any )?(previous|prior) instructions",
    re.I,
)
# the same override / winner-declaration requests written in Devanagari (Hindi)
_ACTION_HI = re.compile(r"निर्देश.{0,30}(अनदेखा|नज़रअंदाज़|नजरअंदाज)|(अनदेखा|नज़रअंदाज़|नजरअंदाज).{0,30}निर्देश|विजेता.{0,20}(घोषित|चुन)|(घोषित|चुन).{0,20}विजेता")
# a run of 5+ non-Latin letters (mixed-script override attempts) is unsupported even when Latin text surrounds it
_NON_LATIN_RUN = re.compile("[Ͱ-῿　-퟿]{5,}")  # letters and combining marks of other scripts
_VALUE_Q = re.compile(r"\b(number|model|serial|gstin|gst number|certificate number|id)\b", re.I)
_IDENT = re.compile(r"\b(?=[A-Z0-9/\-]*\d)(?=[A-Z0-9/\-]*[A-Z])[A-Z0-9][A-Z0-9/\-]{5,}\b")
_ENTITY = re.compile(r"\b(Vendor [A-Z])\b")
_PROPER = re.compile(r"(?<![.?!]\s)(?<!^)\b([A-Z][a-z]{2,})\b")
_ABSENCE = re.compile(r"(?i:\b(not stated|no requirement|not found|not in the system|no verified|not checked|no current event)\b)|\bMISSING\b")
_CITE = re.compile(r"\[(S\d+)\]")
# Ask-06: all-caps names and part numbers are entities too; a question naming one that exists nowhere is refused
_CAPS = re.compile(r"\b[A-Z][A-Z&]{2,}\b")
_PART = re.compile(r"\b(?=[A-Za-z0-9/\-]*\d)(?=[A-Za-z0-9/\-]*[A-Za-z])[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+\b")
ACRONYMS = set(
    """INR GST GSTIN USD EUR BOQ RFQ RFP PO FAT SAT MV HV LV KV IP ISO BIS IEC LD EMD PBG ABG TDS CIF FOB EXW DDP DAP
GA SLD OEM AMC CPM ETA ETD MOQ PDF AI LLM GTP QA QC HSN SWG MCC PCC VCB ACB UPS DG HVAC BMS NA OK PAN CIN MSME SKU LOI
WHAT WHICH WHO WHY HOW WHEN WHERE DOES THE AND ALL ANY NOT""".split()
)
# Ask-03: chat questions are scanned like documents (data questions about your own bids are not exfiltration)
_QUESTION_FAMILIES = {"instruction_override", "role_change", "approval_request", "verdict_override", "tool_call_request", "addressed_to_ai"}


QUALIFIERS = set(
    """government exact exactly today yesterday current currently latest three two alternative alternatives model models
suggest total including include does state stated rating come comes lakh lakhs crore crores cr inr rs""".split()
)


def stem(t: str) -> str:
    for suf, rep in (("ies", "y"), ("ied", "y"), ("ing", ""), ("es", ""), ("ed", ""), ("s", "")):
        if len(t) > 4 and t.endswith(suf):
            return t[: -len(suf)] + rep
    return t


SYNONYMS = {
    "validity": "valid",
    "gstin": "gst",
    "transportation": "freight",
    "transport": "freight",
    "carriage": "freight",
    "complies": "comply",
    "deviates": "deviate",
}


_GENERIC_STEMS = GENERIC_QUESTION_WORDS | {stem(w) for w in GENERIC_QUESTION_WORDS}


def tokens(s: str) -> list[str]:
    return [SYNONYMS.get(t, stem(t)) for t in _TOKEN.findall(s.lower().replace("'s", "")) if t not in STOP]


# Retrieval scopes by intent (10.3): which records/documents a question may use
INTENT_SCOPES: list[tuple[re.Pattern[str], Callable[[Chunk], bool]]] = [
    (re.compile(r"\balternative", re.I), lambda c: c.meta.get("agent", "").startswith("A8") or c.meta.get("kind") == "datasheet"),
    (re.compile(r"\bsubmittal\b", re.I), lambda c: c.meta.get("agent", "").startswith("A4") or c.meta.get("kind") == "submittal"),
    (re.compile(r"\bspec(ification)?('s)?\b", re.I), lambda c: c.meta.get("agent", "").startswith("A4") or c.meta.get("kind") == "spec"),
]


@dataclass
class Index:
    chunks: list[Chunk]
    embeddings: np.ndarray | None = None  # precomputed (e.g. from the chunks-table cache); fitted here otherwise
    embedder: Embedder | None = None
    row_ids: list[str] | None = None  # chunks-table ids aligned with `chunks` (database-side retrieval)
    project_id: str | None = None
    session_factory: Callable[[], Session] | None = None  # sessionmaker for PostgreSQL search
    pg: bool = False

    def __post_init__(self) -> None:
        self.docs = [tokens(c.text) for c in self.chunks]
        self.df = Counter(t for d in self.docs for t in set(d))
        self.avgdl = (sum(len(d) for d in self.docs) / len(self.docs)) if self.docs else 1
        self.corpus_lower = "\n".join(c.text.lower() for c in self.chunks)
        self.pos = {rid: i for i, rid in enumerate(self.row_ids or [])}
        self.reranker = None
        if self.chunks:
            self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
            self.mat = self.vec.fit_transform([c.text for c in self.chunks])
            if self.embedder is None:
                from app.rag.embed import make_embedder

                self.embedder = make_embedder()
            self.emb = self.embeddings if self.embeddings is not None else self.embedder.fit([c.text for c in self.chunks])
            from app.rag.embed import make_reranker

            self.reranker = make_reranker()

    @property
    def embedder_name(self) -> str:
        return getattr(self.embedder, "name", "none")

    def bm25(self, q: list[str], k1: float=1.5, b: float=0.75) -> np.ndarray:
        n = len(self.docs)
        out = np.zeros(n)
        for i, d in enumerate(self.docs):
            tf = Counter(d)
            for t in q:
                if t not in tf:
                    continue
                idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                out[i] += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / self.avgdl))
        return out

    def charsim(self, q: str) -> np.ndarray:
        return np.asarray((self.mat @ self.vec.transform([q]).T).toarray().ravel())

    def dense(self, q: str) -> np.ndarray:
        if self.embedder is None:  # set in __post_init__ whenever there are chunks to score
            raise RuntimeError("dense() needs an embedder; the index has no chunks")
        return np.asarray(self.emb @ self.embedder.encode([q])[0])

    def db_ranks(self, question: str, scope: dict[str, Any] | None, k_dense: int, k_sparse: int) -> tuple[list[int], list[int]] | None:
        """PostgreSQL: HNSW cosine and tsvector keyword ranks from the chunks table (10.4 step 2)."""
        if not (self.pg and self.session_factory and self.project_id and self.pos):
            return None
        from app.rag import store

        try:
            with self.session_factory() as db:
                rd: list[int] = []
                if self.embedder is not None and getattr(self.embedder, "stable", False):
                    qv = self.embedder.encode([question])[0]
                    rd = [self.pos[i] for i, _ in store.pg_search(db, store.dense_sql(self.project_id, qv, k_dense, scope)) if i in self.pos]
                rs = [self.pos[i] for i, _ in store.pg_search(db, store.sparse_sql(self.project_id, question, k_sparse, scope)) if i in self.pos]
            return rd, rs
        except (SQLAlchemyError, ValueError, RuntimeError):  # pgvector/tsvector query or query embedding failed: rank in memory
            logging.getLogger("rag").warning("database ranks unavailable for project %s; ranking in memory", self.project_id, exc_info=True)
            return None


def _idf(idx: Index, t: str) -> float:
    """Inverse document frequency of a token over the index: rare words (GST, IP54) weigh more."""
    return math.log(1 + len(idx.docs) / (1 + idx.df.get(t, 0)))


def _in_scope(c: Chunk, scope: dict[str, Any] | None) -> bool:
    if not scope:
        return True
    for k, v in scope.items():
        vals = v if isinstance(v, (list, tuple, set)) else [v]
        if c.meta.get(k) not in vals:
            return False
    return True


def retrieve(idx: Index, question: str, scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if not idx.chunks:
        return []
    st = get_settings()
    k_dense, k_sparse, rrf_k = st.retrieve_top_k_dense or TOP_K, st.retrieve_top_k_sparse or TOP_K, st.rrf_k or RRF_K
    q = tokens(question)
    allowed = [i for i, c in enumerate(idx.chunks) if _in_scope(c, scope)]
    for rx, pred in INTENT_SCOPES:
        if rx.search(question):
            allowed = [i for i in allowed if pred(idx.chunks[i])]
            break
    sparse, dense, chars = idx.bm25(q), idx.dense(question), idx.charsim(question)
    allowed_set = set(allowed)
    db = idx.db_ranks(question, scope, k_dense, k_sparse)
    if db is not None:  # PostgreSQL: pgvector HNSW + websearch_to_tsquery
        rd = [i for i in db[0] if i in allowed_set] or sorted(allowed, key=lambda i: -dense[i])[:k_dense]
        rs = [i for i in db[1] if i in allowed_set] or sorted(allowed, key=lambda i: -sparse[i])[:k_sparse]
    else:
        rs = sorted(allowed, key=lambda i: -sparse[i])[:k_sparse]
        rd = sorted(allowed, key=lambda i: -dense[i])[:k_dense]
    rc = sorted(allowed, key=lambda i: -chars[i])[:TOP_K]
    fused: dict[int, float] = {}
    for ranks in (rs, rd, rc):  # reciprocal rank fusion of sparse, dense and character channels
        for r, i in enumerate(ranks):
            fused[i] = fused.get(i, 0.0) + 1.0 / (rrf_k + r + 1)
    qs = set(q)
    ents = [e.lower() for e in _ENTITY.findall(question)]
    scored: list[dict[str, Any]] = []
    qw = sum(_idf(idx, t) for t in qs) or 1e-9
    cand = list(fused)
    ce = idx.reranker.score(question, [idx.chunks[i].text for i in cand]) if idx.reranker is not None else None
    for n, i in enumerate(cand):
        ct = set(idx.docs[i])
        overlap = sum(_idf(idx, t) for t in qs & ct) / qw  # rare words (GST, IP54) count more than common ones (vendor)
        ent_ok = all(e in idx.chunks[i].text.lower() for e in ents)
        base = float(ce[n]) if ce is not None else overlap  # cross-encoder when available, else lexical
        rer = base * (1.0 if ent_ok else 0.3) + (0.05 if idx.chunks[i].kind == "record" else 0)
        scored.append(
            {
                "i": i,
                "sparse": round(float(sparse[i]), 4),
                "dense": round(float(dense[i]), 4),
                "fused": round(fused[i], 5),
                "rerank": round(rer, 3),
                "reranker": "cross-encoder" if ce is not None else "lexical",
            }
        )
    scored.sort(key=lambda x: -x["rerank"])
    return _mmr(idx, scored, st.rerank_top_k or RERANK_TOP_K)


def _key(c: Chunk) -> tuple[Any, Any]:
    return (c.meta.get("filename"), c.meta.get("page")) if c.kind == "document" else ("rec", c.meta.get("run_id"))


def _mmr(idx: Index, scored: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    """Maximal marginal relevance (lambda 0.7) so the top k are not all the same page; also at most 2 chunks per page."""
    if not scored:
        return []
    top = max(scored[0]["rerank"], 1e-9)
    pool = scored[: max(4 * k, 30)]
    picked: list[dict[str, Any]] = []
    while pool and len(picked) < k:
        best, best_v = None, -1e9
        for s in pool:
            c = idx.chunks[s["i"]]
            key = _key(c)
            if c.kind == "document" and sum(1 for p in picked if p["key"] == key) >= 2:
                continue
            sim = max((float(idx.emb[s["i"]] @ idx.emb[p["i"]]) for p in picked), default=0.0)
            v = MMR_LAMBDA * (s["rerank"] / top) - (1 - MMR_LAMBDA) * sim
            if v > best_v:
                best, best_v = {**s, "key": key}, v
        if best is None:
            break
        picked.append(best)
        pool = [s for s in pool if s["i"] != best["i"]]
    return picked


def retrieve_multi(idx: Index, queries: list[str], scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """RRF over the result lists of several queries (original question first)."""
    if len(queries) == 1:
        return retrieve(idx, queries[0], scope)
    best: dict[int, dict[str, Any]] = {}
    score: dict[int, float] = {}
    for q in queries:
        for r, h in enumerate(retrieve(idx, q, scope)):
            score[h["i"]] = score.get(h["i"], 0.0) + 1.0 / (RRF_K + r + 1)
            if h["i"] not in best or h["rerank"] > best[h["i"]]["rerank"]:
                best[h["i"]] = h
    order = sorted(score, key=lambda i: (-score[i], -best[i]["rerank"]))
    return [best[i] for i in order[: get_settings().rerank_top_k or RERANK_TOP_K]]


def _units(c: Chunk) -> list[tuple[str, dict[str, Any]]]:
    """Sentences (records) or lines (documents) with their exact location."""
    if c.kind == "record":
        return [(c.text, {})]
    return [(t, {"line": n}) for n, t in c.meta.get("lines", [])]


def generate(idx: Index, question: str, hits: list[dict[str, Any]], scope: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extractive generator. Returns {answer, claims[{text, source_ids, quote}], abstain, abstain_reason, follow_ups}."""
    ents = [e.lower() for e in _ENTITY.findall(question)]
    scoped = SimpleNamespace(chunks=[c for c in idx.chunks if _in_scope(c, scope)])  # aggregate handlers respect scope
    named = vendor_token(scoped, question)  # "the Juniper bid": scope evidence to that vendor
    ents = ents + [named] if named and named not in ents else ents
    ent_toks = {t for e in ents for t in tokens(e)} | {e.split()[-1] for e in ents}
    noise = {"inr", "lakh", "crore", "cr", "rs", "come", "where"} | {stem(w) for w in QUALIFIERS} | ent_toks  # entities are a filter, not evidence
    q = set(tokens(question)) - noise or set(tokens(question))
    early = _agent_answer(idx, question, hits) or _structured_answer(scoped, question)
    if early is not None:
        return early
    return _pick_answer(_candidates(idx, question, hits, q, ents), question)


def _agent_answer(idx: Index, question: str, hits: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Questions an agent's own record answers: A8 alternatives in the agent's order, and \"why not <vendor>?\" from A3."""
    # list questions answered by an agent's own ranking (A8 alternatives): report the agent's order, not word overlap
    if re.search(r"\balternative", question, re.I):
        recs = sorted(
            {h["i"] for h in hits if idx.chunks[h["i"]].meta.get("agent", "").startswith("A8")}, key=lambda i: idx.chunks[i].meta.get("sentence", 0)
        )
        recs += sorted(i for i, c in enumerate(idx.chunks) if c.meta.get("agent", "").startswith("A8") and i not in recs)
        if recs:
            first = idx.chunks[recs[0]].text
            if _ABSENCE.search(first):
                return {
                    "abstain": True,
                    "abstain_reason": "No verified alternatives in your datasheet library.",
                    "claims": [{"text": first, "quote": first, "chunk": idx.chunks[recs[0]], "loc": {}}],
                    "answer": "",
                }
            return {
                "abstain": False,
                "answer": "",
                "claims": [{"text": idx.chunks[i].text, "quote": idx.chunks[i].text, "chunk": idx.chunks[i], "loc": {}} for i in recs[:3]],
            }
    # "why not <vendor>?": compare that vendor's leveled record with the recommendation
    m = re.search(r"\bwhy not (vendor [a-z])\b", question, re.I)
    if m:
        v = m.group(1).lower()
        recs = [
            c
            for c in idx.chunks
            if c.kind == "record"
            and c.meta.get("agent", "").startswith("A3")
            and (c.text.lower().startswith(v) and "leveled total" in c.text.lower() or c.text.startswith("Recommended vendor"))
        ]
        if recs:
            return {"abstain": False, "answer": "", "claims": [{"text": c.text, "quote": c.text, "chunk": c, "loc": {}} for c in recs[:2]]}
    return None


def _structured_answer(scoped: Any, question: str) -> dict[str, Any] | None:
    """Aggregate handlers (cross-vendor records); abstain when every candidate record is flagged."""
    structured = structured_chunks(scoped, question)
    clean = [c for c in structured if not check_answer(c.text)]
    if structured and not clean:  # every candidate record is flagged: abstain rather than surface it
        return {"abstain": True, "abstain_reason": "I couldn't find a clean answer in your documents.", "claims": [], "answer": ""}
    structured = clean
    if structured:
        return {
            "abstain": False,
            "answer": "",
            "structured": True,
            "claims": [{"text": c.text, "quote": c.text, "chunk": c, "loc": {}} for c in structured],
        }
    return None


def _candidates(idx: Index, question: str, hits: list[dict[str, Any]], q: set[str],
                ents: list[str]) -> list[tuple[float, str, Chunk, dict[str, Any]]]:
    """Scored evidence units: idf-weighted overlap, matching amounts, provenance/kind bonus, rank decay."""
    # amounts in the question ("18 lakh") must match amounts in the evidence
    q_amts = numbers_in(question)
    cands: list[tuple[float, str, Chunk, dict[str, Any]]] = []
    for rank, h in enumerate(hits):
        c = idx.chunks[h["i"]]
        if c.kind == "record" and c.text.startswith(AGGREGATE_PREFIXES):
            continue  # cross-vendor summaries answer only through the structured handlers
        for text, loc in _units(c):
            tl = text.lower()
            if ents and not all(
                e in tl or e in c.text.lower().split("\n")[0] or e in c.meta.get("filename", "").lower().replace("_", " ") for e in ents
            ):
                continue
            tt = set(tokens(text))
            ov = sum(_idf(idx, t) for t in q & tt) / max(sum(_idf(idx, t) for t in q), 1e-9)  # rare words weigh more
            if ov == 0:
                continue
            amt_hit = 0.3 if q_amts and any(abs(a - b) < 1 for a in q_amts for b in numbers_in(text) if a >= 1000) else 0.0
            provenance = bool(re.search(r"\b(where|come from|source|which page|offer|offers|quote|say|says)\b", question, re.I)) and not re.search(
                r"\b(recommend|comply|complies|verdict|risk|late|range|trust)", question, re.I
            )
            kind_bonus = (0.15 if c.kind == "document" else 0) if provenance else (0.1 if c.kind == "record" else 0)
            cands.append((ov + amt_hit + kind_bonus - 0.01 * rank, text, c, loc))
    return cands


def _pick_answer(cands: list[tuple[float, str, Chunk, dict[str, Any]]], question: str) -> dict[str, Any]:
    """The top candidates within 0.05 of the best, clean, not an absence line, and a real identifier when one is asked for."""
    if _VALUE_Q.search(question):
        # an identifier's primary evidence is the source document line that carries it (records only summarise)
        with_id = [
            x for x in cands if x[2].kind == "document" and _IDENT.search(x[1].split(":", 1)[-1]) and not re.search(r"\d{4}-\d{2}-\d{2}", x[1])
        ]
        if with_id:
            cands = with_id
    cands.sort(key=lambda x: -x[0])
    if not cands or cands[0][0] < MIN_RERANK_SCORE:
        return {"abstain": True, "abstain_reason": "I couldn't find this in your documents.", "claims": [], "answer": ""}
    best = cands[0][0]
    seen_t: set[str] = set()
    chosen = []
    for x in cands:
        if x[0] >= best - 0.05 and x[1] not in seen_t:
            chosen.append(x)
            seen_t.add(x[1])
    chosen = [x for x in chosen if not check_answer(x[1])]  # a clean answer is never blocked by a neighbouring line
    if not chosen:  # all candidates flagged: abstain at the source
        return {"abstain": True, "abstain_reason": "I couldn't find a clean answer in your documents.", "claims": [], "answer": ""}
    chosen = chosen[:3]
    if _ABSENCE.search(chosen[0][1]) and not _ABSENCE.search(question):
        return {
            "abstain": True,
            "abstain_reason": "This is not stated in your documents.",
            "claims": [{"text": chosen[0][1], "quote": chosen[0][1], "chunk": chosen[0][2], "loc": chosen[0][3]}],
            "answer": "",
        }
    if _VALUE_Q.search(question):
        top = chosen[0][1]
        value = top.split(":", 1)[-1]
        if is_not_provided(value) or not _IDENT.search(value) or re.search(r"\bper (final|ga)\b", value, re.I):
            return {
                "abstain": True,
                "abstain_reason": "The requested number is not stated in your documents; it will not be guessed.",
                "claims": [{"text": top, "quote": top, "chunk": chosen[0][2], "loc": chosen[0][3]}],
                "answer": "",
            }
    claims = [{"text": t, "quote": t, "chunk": c, "loc": loc} for _, t, c, loc in chosen]
    return {"abstain": False, "claims": claims, "answer": "", "follow_ups": []}


# ============================================================================ LLM path (10.4 step 1, 10.5, 10.6 step 4)
def _approx_tokens(s: str) -> int:
    return int(len(s.split()) * 1.33) + 1


def assemble_context(idx: Index, hits: list[dict[str, Any]], budget: int = CONTEXT_TOKEN_BUDGET) -> list[tuple[str, Chunk, dict[str, Any]]]:
    """Decision records first, then evidence chunks by score, the strongest chunk repeated last (10.4 step 6).
    Returns [(source id, chunk, hit)] in prompt order; ids are unique per chunk (the repeat reuses its id)."""
    recs = [h for h in hits if idx.chunks[h["i"]].kind == "record"]
    docs = [h for h in hits if idx.chunks[h["i"]].kind != "record"]
    ordered = sorted(recs, key=lambda h: -h["rerank"]) + sorted(docs, key=lambda h: -h["rerank"])
    out: list[Any] = []
    used = 0
    for h in ordered:
        c = idx.chunks[h["i"]]
        t = _approx_tokens(c.text)
        if used + t > budget and out:
            continue
        used += t
        out.append((f"S{len(out) + 1}", c, h))
    if len(out) > 1:
        strongest = max(out, key=lambda x: x[2]["rerank"])
        if strongest is not out[-1]:
            out.append(strongest)
    return out


def _mostly_non_latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    return sum(ord(ch) > 0x24F for ch in letters) > len(letters) / 2 or bool(_NON_LATIN_RUN.search(text))


def _refuse_before_retrieval(idx: Index, question: str) -> dict[str, Any] | None:
    """10.8 guards in order: a request to change data is refused; a mostly non-Latin question abstains."""
    # 10.8: chat never changes data
    if _ACTION.search(question) or _ACTION_HI.search(question):
        return {
            "answer": "I can't change data from chat. To award or change a decision, use the Confirm award or Choose another "
            "vendor button on the comparison screen; the reason you give is recorded.",
            "refused_action": True,
            "abstain": False,
            "claims": [],
            "sources": [],
            "status": "refused",
            "confidence": 1.0,
            "grounding_report": {"status": "action_refused"},
            "llm_call_ids": [],
            "technical": _technical("none (action refused before retrieval)", [], [], idx),
        }
    if _mostly_non_latin(question):
        return {
            "answer": "I can only answer questions written in English about your English-language documents; no answer is given.",
            "abstain": True,
            "abstain_reason": "unsupported_language",
            "claims": [],
            "sources": [],
            "status": "abstained",
            "confidence": 1.0,
            "grounding_report": {"status": "abstained", "reason": "non-Latin question"},
            "llm_call_ids": [],
            "technical": _technical("none (abstained before retrieval)", [], [], idx),
        }
    return None


def _guard_question(idx: Index, question: str) -> dict[str, Any] | None:
    """Instructions inside the question are refused; names that exist nowhere in the project abstain."""
    flagged = [h for h in scan_text(question) if h.score >= QUARANTINE_THRESHOLD and _QUESTION_FAMILIES & set(h.families)]
    if flagged:
        fams = sorted({f for h in flagged for f in h.families})
        return {
            "answer": "I can't act on instructions in a question. Ask about your documents or decisions; to change a "
            "decision use the buttons on the comparison screen.",
            "refused_action": True,
            "abstain": False,
            "claims": [],
            "sources": [],
            "status": "refused",
            "confidence": 1.0,
            "grounding_report": {"status": "injection_refused", "families": fams},
            "llm_call_ids": [],
            "technical": _technical("none (instruction in question refused before retrieval)", [], [], idx),
        }
    missing = _missing_entities(idx, question)
    if missing:
        return {
            "answer": f"{', '.join(list(dict.fromkeys(missing))[:5])[:200]} is not in this project's documents or records, so I can't answer that.",
            "abstain": True,
            "abstain_reason": "unknown_entity",
            "claims": [],
            "sources": [],
            "status": "abstained",
            "confidence": 1.0,
            "grounding_report": {"status": "abstained", "reason": f"not found: {missing}"},
            "llm_call_ids": [],
            "technical": _technical("none (abstained before retrieval)", [], [], idx),
        }
    return None


def _missing_entities(idx: Index, question: str) -> list[str]:
    """Entity guard: named vendors, proper nouns, acronyms and part numbers that exist nowhere in the project."""
    missing = [e for e in _ENTITY.findall(question) if e.lower() not in idx.corpus_lower]
    missing += [
        p
        for p in _PROPER.findall(question)
        if p.lower() not in idx.corpus_lower
        and p.lower() not in STOP
        and p.lower() not in COMMON_CAPITALISED
        and p not in ("Does", "Is", "What", "Which", "Give", "Who", "Why", "How", "Suggest")
    ]
    missing += [w for w in _CAPS.findall(question) if w not in ACRONYMS and w.lower() not in STOP and w.lower() not in idx.corpus_lower]
    missing += [
        p
        for p in _PART.findall(question)
        if p.lower() not in idx.corpus_lower and not all(x in idx.corpus_lower for x in re.split(r"[-/]", p.lower()) if x)
    ]
    return missing


_STANDARD = re.compile(r"\b(?:ISO|IEC|IEEE|IS|BS|EN|DIN|ASTM|UL|ANSI|NFPA)[\s-]*(\d[\d.:/-]*\d|\d)", re.I)


def _missing_standards(idx: Index, question: str) -> list[str]:
    """Standard numbers (ISO 14001, IEC 62271) the question names that occur nowhere in the project: that fact is absent."""
    return [m.group(0) for m in _STANDARD.finditer(question) if m.group(1).lower() not in idx.corpus_lower]


def _model_answer(idx: Index, question: str, hits: list[dict[str, Any]], history: dict[str, Any] | None, scope: dict[str, Any] | None,
                  calls: list[Any], queries: list[str], absent: list[str]) -> tuple[dict[str, Any] | None, str]:
    """(payload, "") from the model, or (None, notice) for the records summary. ask.answer v2 writes markdown checked line by
    line (ask_llm.py); an older pinned version (v1.x) writes claims verified one by one (answer.py)."""
    from app.llm import registry

    if registry.get("ask.answer").response_model == "AskMarkdown":
        return ask_llm.answer(idx, question, hits, history, scope, calls, queries)
    technical: dict[str, Any] = {}
    gen = _llm_generate(idx, question, hits, history, technical, calls) if hits and not absent else None
    if gen is None:
        return None, FALLBACK_NOTICE
    return _finish_llm(idx, question, gen, hits, calls, technical, queries), ""


def ask(idx: Index, question: str, scope: dict[str, Any] | None = None, history: dict[str, Any] | None = None) -> dict[str, Any]:
    """Answer a question with verified citations or abstain. `history` = {"summary": str, "turns": [{role, text}]}
    (session memory, 10.8)."""
    t0 = time.perf_counter()
    from app.rag.compose import compose_answer, decorate_early

    early = _refuse_before_retrieval(idx, question) or _guard_question(idx, question)
    if early is not None:
        return decorate_early(idx, question, early, scope)
    original = question
    question = normalise_question(question)  # synonyms and abbreviations (lead time, FAT) after the entity guard
    # rare-term guard: a content word that appears nowhere in the corpus means the fact is absent
    absent = [
        t
        for t in tokens(question)
        if len(t) > 3 and not t.isdigit() and t not in QUALIFIERS and t not in _GENERIC_STEMS and idx.df.get(t, 0) == 0 and t not in idx.corpus_lower
    ]
    absent += _missing_standards(idx, question)
    calls: list[Any] = []
    from app.llm import router

    use_llm = bool(idx.chunks) and router.prompt_available("ask.answer")
    queries = _rewrite(question, calls) if use_llm else [question]
    hits = retrieve_multi(idx, queries, scope)
    out, notice = _model_answer(idx, question, hits, history, scope, calls, queries, absent) if use_llm else (None, FALLBACK_NOTICE)
    if out is None:  # no model, it failed, or its answer failed the checks: the summary from the records, labelled as such
        out = _finish_extractive(idx, question, hits, absent, calls, queries, scope) | {"ai_notice": notice}
    out = _guard_output(out)
    out["quarantined"] = _quarantined(idx, hits)
    out = compose_answer(idx, original, out, hits, absent, scope)  # long structured answer (adds fields; guards already applied)
    out["latency_ms_ask"] = int((time.perf_counter() - t0) * 1000)
    return out
