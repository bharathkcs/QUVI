"""Code hygiene gates (quality gate W7).

1. Broad exception handlers (`except Exception`, `except BaseException`, bare `except:`) in backend/app are allowed only at
   the boundary sites listed in BROAD_EXCEPT_ALLOWLIST, and none of them may simply `pass`.
2. No file over 800 lines and no function over 50 lines in backend/app (Python) and web/ (TS/TSX, simple brace scan).
3. No pickle-family imports in backend/app (model artifacts are JSON + LightGBM text with a SHA-256 manifest).

Allowlists must only shrink: an entry that no longer matches anything fails the test so it gets removed.
"""
from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "backend" / "app"
WEB = REPO / "web"
WEB_DIRS = ("app", "components", "lib")
MAX_FILE_LINES = 800
MAX_FUNCTION_LINES = 50

# path:function -> why this site must catch everything. Each logs with context, re-raises, or returns a typed failure.
BROAD_EXCEPT_ALLOWLIST: dict[str, str] = {
    "app/agents/a2_vendor_trust/providers.py:LiveRegistryProvider.lookup": "external provider calls (SAM.gov, RDAP); failure = NOT_CHECKED, logged",
    "app/api/routes_proof.py:_warm_ask_index": "best-effort Ask index pre-build after a demo load; logged, Ask builds it later",
    "app/api/routes_proof.py:demo_load": "the template copy is an optimisation; any failure is logged and the real pipeline runs",
    "app/api/routes_auth.py:_build_shared_sample": "guest demo: the template copy is an optimisation; any failure is logged and the real pipeline runs",
    "app/demo_jobs.py:start.<locals>.run": "background job boundary: the UI gets a plain failure, the cause is logged",
    "app/jobs.py:run_job": "background job boundary (Step 1): the job is marked failed with a plain message, the cause is logged",
    "app/api/routes_items.py:connect_imap": "mailbox sign-in: any IMAP/network/key failure becomes one clear 422, never a 500",
    "app/demo_template.py:prewarm.<locals>.run": "background prewarm boundary: a failure only means the first click builds it; logged",
    "app/warmup.py:import_heavy": "a library that fails to import must not stop the server; logged",
    "app/api/routes_items.py:_ai_models": "LLM router status on a status page; reports rules-only instead of failing",
    "app/api/routes_trust.py:_reverify": "PDF parser boundary (PyMuPDF FzErrorBase is not a stdlib type); logged",
    "app/conductor/graphs.py:_node.<locals>.run": "records the node outcome, then re-raises",
    "app/conductor/graphs.py:_invoke": "LangGraph build boundary; logged, falls back to the plain event chain",
    "app/conductor/graphs.py:pending_award": "LangGraph checkpoint read; logged, page shows no pending award",
    "app/conductor/outbox.py:process": "background worker: event handler failure stored on the row and retried",
    "app/conductor/outbox.py:run_message_worker": "background worker: message provider failure stored and retried",
    "app/conductor/watch.py:_fetch_articles": "external news provider call; failure recorded per source",
    "app/llm/router.py:_record": "audit-row write must never fail the LLM call it describes; logged",
    "app/llm/router.py:_insert_retry_loop": "background writer thread; logged",
    "app/llm/router.py:_call_model": "provider call boundary; error recorded, retried or raised as LLMFailed",
    "app/main.py:scheduler": "background scheduler loop; logged, next tick retries",
    "app/main.py:_record_usage": "request-boundary usage logging must never fail the response; logged",
    "app/ml/calibrate.py:run": "offline job: a broken collector is reported in the result, logged",
    "app/observability/metrics.py:render_all": "metrics scrape must not 500; reported as a series, logged",
    "app/parsing/vision.py:vision_page": "LLM provider call; recorded, next candidate tried",
    "app/persist.py:persist_envelope": "savepoint around normalised-table writes; logged, run envelope stays authoritative",
    "app/rag/compose.py:compose_answer": "composing is an add-on; the verified base answer is always returned; logged",
    "app/rag/embed.py:make_embedder": "third-party model load; noticed, falls back to the LSA embedder",
    "app/rag/embed.py:make_reranker": "third-party model load; noticed, falls back to the lexical reranker",
    "app/services.py:_build_index": "chunk persistence is a cache; logged, in-memory index still served",
    "app/trust/audit_chain.py:write_money_event": "re-raised as the typed MoneyGateError",
    "app/trust/decisions.py:_stamp_recommendations": "decision record stamping must never block the recommendation; logged",
    "app/trust/evidence_store.py:store_run_evidence": "evidence rows are a mirror of the envelope; logged, returns []",
}

# Over-long functions still waiting to be split, as path:function -> reason. Must stay empty for backend/app.
LONG_FUNCTION_ALLOWLIST: dict[str, str] = {}

LONG_FILE_ALLOWLIST: dict[str, str] = {}

PICKLE_MODULES = {"pickle", "cPickle", "_pickle", "dill", "cloudpickle", "joblib", "shelve"}


def _rel(p: Path) -> str:
    return p.relative_to(REPO).as_posix()


def _app_rel(p: Path) -> str:
    return p.relative_to(APP.parent).as_posix()


def _py_files() -> list[Path]:
    return sorted(APP.rglob("*.py"))


def _web_files() -> list[Path]:
    out: list[Path] = []
    for d in WEB_DIRS:
        out += [p for p in (WEB / d).rglob("*") if p.suffix in (".ts", ".tsx") and not p.name.endswith(".d.ts")]
    return sorted(out)


# ------------------------------------------------------------------ Python walking with qualified names
def _qualified_defs(tree: ast.AST) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    found: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                found.append((name, child))
                visit(child, f"{name}.<locals>.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def _is_broad(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    names = t.elts if isinstance(t, ast.Tuple) else [t]
    return any(isinstance(n, ast.Name) and n.id in ("Exception", "BaseException") for n in names)


def _broad_handlers() -> tuple[Counter[str], list[str]]:
    sites: Counter[str] = Counter()
    silent: list[str] = []
    for p in _py_files():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        owner: dict[int, str] = {}
        for name, fn in _qualified_defs(tree):
            for node in ast.walk(fn):
                if isinstance(node, ast.ExceptHandler):
                    owner[id(node)] = name  # innermost def wins: inner functions are visited later
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and _is_broad(node):
                key = f"{_app_rel(p)}:{owner.get(id(node), '<module>')}"
                sites[key] += 1
                if all(isinstance(s, ast.Pass) for s in node.body):
                    silent.append(f"{key} (line {node.lineno})")
    return sites, silent


def _py_long_functions() -> dict[str, int]:
    out: dict[str, int] = {}
    for p in _py_files():
        for name, fn in _qualified_defs(ast.parse(p.read_text(encoding="utf-8"))):
            n = (fn.end_lineno or fn.lineno) - fn.lineno + 1
            if n > MAX_FUNCTION_LINES:
                out[f"backend/{_app_rel(p)}:{name}"] = n
    return out


# ------------------------------------------------------------------ TS/TSX brace scan
_TS_START = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(?P<f>[A-Za-z_$][\w$]*)"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+(?P<v>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)"
)
_STRIP = re.compile(r"//.*$|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`")


def _ts_long_functions_in(rel: str, text: str) -> dict[str, int]:
    """Named function declarations and `const X = (...) => {` bodies, measured by brace depth (comments/strings stripped)."""
    lines = [_STRIP.sub("", ln) for ln in text.splitlines()]
    out: dict[str, int] = {}
    for i, ln in enumerate(lines):
        m = _TS_START.match(ln)
        if not m:
            continue
        name, depth, opened = m.group("f") or m.group("v"), 0, False
        for j in range(i, len(lines)):
            for ch in lines[j]:
                if ch == "{":
                    depth, opened = depth + 1, True
                elif ch == "}":
                    depth -= 1
            if opened and depth <= 0:
                if j - i + 1 > MAX_FUNCTION_LINES:
                    out[f"{rel}:{name}"] = j - i + 1
                break
            if not opened and lines[j].rstrip().endswith(";"):
                break  # expression-bodied arrow or plain assignment
    return out


def _web_long_functions() -> dict[str, int]:
    out: dict[str, int] = {}
    for p in _web_files():
        out.update(_ts_long_functions_in(_rel(p), p.read_text(encoding="utf-8")))
    return out


# ------------------------------------------------------------------ tests
def test_broad_excepts_only_at_allowlisted_boundaries() -> None:
    sites, _ = _broad_handlers()
    unexpected = sorted(k for k in sites if k not in BROAD_EXCEPT_ALLOWLIST)
    stale = sorted(k for k in BROAD_EXCEPT_ALLOWLIST if k not in sites)
    assert not unexpected, f"catch a specific exception instead (or justify a boundary in the allowlist): {unexpected}"
    assert not stale, f"allowlisted broad except no longer present; remove it: {stale}"
    assert sum(sites.values()) <= len(BROAD_EXCEPT_ALLOWLIST) + 1, f"too many broad handlers per allowlisted site: {sites}"


def test_no_broad_except_just_passes() -> None:
    _, silent = _broad_handlers()
    assert not silent, f"broad except with only `pass` (log, re-raise or return a typed failure): {silent}"


def test_no_file_over_800_lines() -> None:
    files = [*_py_files(), *_web_files()]
    too_long = {_rel(p): n for p in files if (n := len(p.read_text(encoding="utf-8").splitlines())) > MAX_FILE_LINES}
    unexpected = {k: v for k, v in too_long.items() if k not in LONG_FILE_ALLOWLIST}
    assert not unexpected, f"split these files (max {MAX_FILE_LINES} lines): {unexpected}"
    assert not [k for k in LONG_FILE_ALLOWLIST if k not in too_long], "remove stale LONG_FILE_ALLOWLIST entries"


def test_no_function_over_50_lines() -> None:
    long_fns = {**_py_long_functions(), **_web_long_functions()}
    unexpected = {k: v for k, v in long_fns.items() if k not in LONG_FUNCTION_ALLOWLIST}
    stale = [k for k in LONG_FUNCTION_ALLOWLIST if k not in long_fns]
    assert not unexpected, f"split these functions (max {MAX_FUNCTION_LINES} lines): {unexpected}"
    assert not stale, f"remove stale LONG_FUNCTION_ALLOWLIST entries: {stale}"


def test_backend_allowlist_for_long_functions_is_empty() -> None:
    assert not [k for k in LONG_FUNCTION_ALLOWLIST if k.startswith("backend/")]


def test_no_pickle_imports_in_app() -> None:
    hits = []
    for p in _py_files():
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            hits += [f"{_app_rel(p)}:{node.lineno} {m}" for m in mods if m.split(".")[0] in PICKLE_MODULES]
    assert not hits, f"pickle-family import (use JSON / LightGBM text + manifest): {hits}"


def test_ts_brace_scan_measures_function_bodies() -> None:
    body = "\n".join(["  x();"] * 60)
    src = f"export function Big() {{\n{body}\n}}\nconst Small = () => {{\n  return 1;\n}};\nconst Expr = (a: number) => a + 1;\n"
    assert _ts_long_functions_in("f.tsx", src) == {"f.tsx:Big": 62}


def test_broad_except_detection() -> None:
    tree = ast.parse("try:\n    f()\nexcept (ValueError, Exception):\n    pass\ntry:\n    f()\nexcept KeyError:\n    pass\n")
    handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]
    assert [_is_broad(h) for h in handlers] == [True, False]
