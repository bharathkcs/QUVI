"""LLM router (spec 11.1). Every model call in the product goes through `complete()`.

Agents ask for a prompt (which names its *role*), never a model:

    res = router.complete("a3.extract_bid", {"vendor": name}, sources=[Source(...)], run_id=run_id)
    res.data      # validated Pydantic object (prompt's response_model) or text
    res.meta      # model, tokens, cached tokens, cost, latency, prompt version, llm_call id

Behaviour
- Mode (`ai.mode`, locked by LLM_MODE): off/none = no calls at all (`LLMUnavailable`, callers use their
  deterministic path); cloud = LLM_MODEL_<ROLE>; local = LOCAL_MODEL_<ROLE> via Ollama; hybrid = local first,
  cloud on timeout or validation failure (logged).
- A cloud model is only tried when its provider key is present, so nothing leaves the machine by accident.
- Fallback chain per role: primary, then LLM_FALLBACK_MODEL.
- Retries on 429/5xx/connection/timeout with jittered exponential backoff (LLM_MAX_RETRIES). A validation
  failure gets exactly one repair attempt with the validation error appended (instructor), then fails.
- Concurrency limit per provider (Redis semaphore when REDIS_URL is set, else in-process).
- Monthly budget cap: at 80% `budget_state()` reports "warning"; at 100% only FAST and free (local) models run.
- Temperature-0 calls are cached (app cache, 7 days). Provider prompt caching marks the document prefix
  cacheable (Anthropic `cache_control`), and cached token counts are logged.
- Each call writes an append-only `llm_calls` row; cost comes from config/model_costs.yaml.

Tests replace the network with `set_transport(...)` (recorded fixtures); see tests/prompts/."""
from __future__ import annotations
from app.llm.registry import Prompt
from collections.abc import Iterator

import contextvars
import hashlib
import json
import logging
import random
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from app.errors import DB_ERRORS, REDIS_ERRORS

from app.config import get_settings
from app.llm import activities, cache, costs, registry
from app.llm.schemas import SCHEMAS

log = logging.getLogger("llm")

PROVIDER_KEYS = {"anthropic": "anthropic_api_key", "openai": "openai_api_key", "gemini": "gemini_api_key",
                 "azure": "azure_openai_api_key", "ollama": None, "ollama_chat": None, "mock": None}


class LLMUnavailable(RuntimeError):
    """No model may be called for this role (mode off, no key, budget exhausted). Use the deterministic path."""


class LLMFailed(RuntimeError):
    """Every candidate model failed (network or validation); the readable reason is in the message."""


@dataclass
class Source:
    """One <source> block of context. Text inside is data, never instructions (12.4)."""
    id: str
    text: str
    file: str | None = None
    page: int | None = None
    lines: str | None = None

    def block(self) -> str:
        attrs = f'id="{self.id}"' + (f' file="{self.file}"' if self.file else "") + (f' page="{self.page}"' if self.page is not None else "") \
            + (f' lines="{self.lines}"' if self.lines else "")
        safe = self.text.replace("</source>", "</ source>")
        return f"<source {attrs}>\n{safe}\n</source>"


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int = 0


@dataclass
class LLMResult:
    data: Any
    model: str
    prompt: str
    prompt_version: str
    role: str
    temperature: float
    tokens_in: int = 0
    tokens_out: int = 0
    cached_tokens: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    cost_known: bool = True
    cache_hit: bool = False
    call_id: str | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def run_meta(self) -> dict[str, Any]:
        return {"models": [self.model], "tokens_in": self.tokens_in, "tokens_out": self.tokens_out, "cached_tokens": self.cached_tokens,
                "cost_usd": self.cost_usd, "latency_ms": self.latency_ms, "temperature": self.temperature,
                "prompt_versions": {self.prompt: self.prompt_version}}


# A transport turns (model, messages, response_model, params) into (data, Usage). The default uses LiteLLM +
# instructor; tests install a fixture transport.
Transport = Callable[[str, list[dict[str, Any]], "type[BaseModel] | None", dict[str, Any]], "tuple[Any, Usage]"]
_transport: Transport | None = None
_transport_always_available = False


def set_transport(t: Transport | None, always_available: bool = True) -> None:
    """Install a transport (tests, evaluation with recorded fixtures). `None` restores LiteLLM."""
    global _transport, _transport_always_available
    _transport, _transport_always_available = t, bool(t) and always_available


@contextmanager
def using_transport(t: Transport, always_available: bool = True) -> Iterator[None]:
    prev = (_transport, _transport_always_available)
    set_transport(t, always_available)
    try:
        yield
    finally:
        set_transport(*prev)


def _active_transport() -> Transport:
    """Test/eval transport if one is installed; in replay mode the recorded-run reader; else LiteLLM."""
    if _transport is not None:
        return _transport
    if mode() == "replay":
        from app.llm.replay import replay_transport
        return replay_transport()
    return _litellm_transport


# ------------------------------------------------------------------------------------------- configuration
def _rc(key: str) -> Any:
    try:
        from app import runtime_config
        return runtime_config.get(None, key)
    except (ImportError, LookupError, ValueError):
        log.warning("runtime config %s unavailable; using the settings default", key, exc_info=True)
        return None


_MODE_OVERRIDE: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_mode_override", default=None)


@contextmanager
def mode_override(value: str) -> Iterator[None]:
    """Per-request LLM mode (e.g. `replay` for a recorded demo load). Task-local: never touches os.environ or the
    cached settings, so concurrent requests keep their own mode."""
    token = _MODE_OVERRIDE.set(value)
    try:
        yield
    finally:
        _MODE_OVERRIDE.reset(token)


def mode() -> str:
    m = str(_MODE_OVERRIDE.get() or _rc("ai.mode") or get_settings().llm_mode or "off").lower()
    if m == "live":                                   # X-04 name for the cloud path
        return "cloud"
    return "off" if m in ("none", "off", "") else m


def _provider(model: str) -> str:
    return model.split("/", 1)[0] if "/" in model else "openai"


def provider_key(attr: str) -> str:
    """A provider key: the one saved in the admin console wins, else the environment (.env). Never logged."""
    from app.secret_store import console_secret

    return console_secret(attr.upper()) or str(getattr(get_settings(), attr, "") or "")


def _has_key(model: str) -> bool:
    if _transport_always_available:
        return True
    p = _provider(model)
    if p not in PROVIDER_KEYS:
        return False
    attr = PROVIDER_KEYS[p]
    return attr is None or bool(provider_key(attr))


def _cloud_model(role: str) -> str:
    s = get_settings()
    return str(_rc(f"ai.model.{role}") or getattr(s, f"llm_model_{role.lower()}"))


def _local_model(role: str) -> str:
    s = get_settings()
    model: str = getattr(s, "local_model_fast" if role == "JUDGE" else f"local_model_{role.lower()}")
    return model


def candidates(role: str, preferred: str = "") -> list[str]:
    """Ordered models to try for a role in the current mode (empty = unavailable). `preferred` is the model the
    console picked for the calling activity; it goes first, the role's models stay as the fallback."""
    m = mode()
    if m == "off":
        return []
    if m == "replay":                                 # X-04: recorded responses only; no key, no budget, no network
        return [_cloud_model(role)]
    if m == "local":
        chain = [_local_model(role)]
    elif m == "hybrid":
        chain = [_local_model(role), _cloud_model(role)]
    else:
        chain = [_cloud_model(role)]
    if preferred and m != "local":
        chain = [preferred] + [c for c in chain if c != preferred]
    fb = str(_rc("ai.fallback_model") or get_settings().llm_fallback_model or "")
    if fb and fb not in chain:
        chain.append(fb)
    if m != "local":
        chain = [c for c in chain if _provider(c) not in ("ollama", "ollama_chat") or m == "hybrid"]
    state = budget_state()
    if state == "exhausted" and role != "FAST":
        chain = [c for c in chain if costs.is_free(c)]
    return [c for c in chain if _has_key(c)]


def available(role: str) -> bool:
    return bool(candidates(role))


def prompt_available(name: str) -> bool:
    try:
        return available(registry.get(name).role)
    except KeyError:
        return False


# ------------------------------------------------------------------------------------------- budget
def month_to_date_cost() -> float:
    try:
        from sqlalchemy import func, select
        from sqlalchemy.orm import sessionmaker

        from app.db import get_engine
        from app.models import LlmCall
        start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        with sessionmaker(get_engine())() as db:
            return float(db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0)).where(LlmCall.created_at >= start)) or 0.0)
    except DB_ERRORS:
        log.warning("month-to-date LLM cost unavailable; treating spend as 0", exc_info=True)
        return 0.0


def budget_cap() -> float:
    v = _rc("ai.monthly_budget_usd")
    return float(v) if v else float(get_settings().llm_monthly_budget_usd or 0.0)


def budget_state() -> str:
    cap = budget_cap()
    if cap <= 0:
        return "ok"
    spent = month_to_date_cost()
    return "exhausted" if spent >= cap else "warning" if spent >= 0.8 * cap else "ok"


# ------------------------------------------------------------------------------------------- concurrency
_local_sems: dict[str, threading.BoundedSemaphore] = {}
_sem_lock = threading.Lock()


@contextmanager
def _slot(provider: str) -> Iterator[None]:
    limit = max(1, get_settings().llm_max_concurrency)
    url = get_settings().redis_url
    if url:
        try:
            import redis
            r = redis.Redis.from_url(url)
            key, me, deadline = f"pdesk:llm:sem:{provider}", uuid.uuid4().hex, time.time() + get_settings().llm_timeout_seconds
            while True:
                now_ = time.time()
                r.zremrangebyscore(key, 0, now_ - get_settings().llm_timeout_seconds * 2)   # stale holders
                r.zadd(key, {me: now_})
                rank = r.zrank(key, me)
                if isinstance(rank, int) and rank < limit:
                    break
                r.zrem(key, me)
                if now_ > deadline:
                    raise LLMFailed(f"Too many concurrent calls to {provider}; try again shortly.")
                time.sleep(0.05 + random.random() * 0.1)
            try:
                yield
            finally:
                r.zrem(key, me)
            return
        except LLMFailed:
            raise
        except REDIS_ERRORS:
            log.warning("redis semaphore unavailable; using in-process limit")
    with _sem_lock:
        sem = _local_sems.setdefault(provider, threading.BoundedSemaphore(limit))
    with sem:
        yield


# ------------------------------------------------------------------------------------------- transport (LiteLLM)
_RETRYABLE_NAMES = {"RateLimitError", "ServiceUnavailableError", "InternalServerError", "APIConnectionError", "Timeout",
                    "APITimeoutError", "BadGatewayError"}


def _provider_credentials(model: str) -> dict[str, Any]:
    """Key (and Azure endpoint/version) from Settings, which read .env; LiteLLM does not load .env itself."""
    s = get_settings()
    p = _provider(model)
    attr = PROVIDER_KEYS.get(p)
    out: dict[str, Any] = {}
    if attr and provider_key(attr):
        out["api_key"] = provider_key(attr)
    if p == "azure":
        if s.azure_openai_endpoint:
            out["api_base"] = s.azure_openai_endpoint
        if s.azure_openai_api_version:
            out["api_version"] = s.azure_openai_api_version
    return out


def _litellm_transport(model: str, messages: list[dict[str, Any]], response_model: Any, params: dict[str, Any]) -> tuple[Any | str, Usage]:
    import litellm
    s = get_settings()
    if s.langfuse_enabled and "langfuse" not in (litellm.success_callback or []):
        litellm.success_callback = list(litellm.success_callback or []) + ["langfuse"]
        litellm.failure_callback = list(litellm.failure_callback or []) + ["langfuse"]
    kw = dict(model=model, messages=messages, temperature=params["temperature"], top_p=params["top_p"],
              max_tokens=s.llm_max_output_tokens, timeout=s.llm_timeout_seconds, num_retries=0)
    if params.get("seed") is not None and _provider(model) not in ("anthropic",):
        kw["seed"] = params["seed"]
    if _provider(model) in ("ollama", "ollama_chat"):
        kw["api_base"] = s.ollama_base_url
    kw.update(_provider_credentials(model))
    if response_model is None:
        raw = litellm.completion(**kw)
        data = raw.choices[0].message.content or ""
    else:
        import instructor
        mode_ = instructor.Mode.JSON if _provider(model) in ("ollama", "ollama_chat") else instructor.Mode.TOOLS
        client = instructor.from_litellm(litellm.completion, mode=mode_)
        data, raw = client.chat.completions.create_with_completion(response_model=response_model, max_retries=1, **kw)
    u = getattr(raw, "usage", None)
    cached = 0
    if u is not None:
        det = getattr(u, "prompt_tokens_details", None)
        cached = int(getattr(det, "cached_tokens", 0) or 0) if det else 0
        cached = cached or int(getattr(u, "cache_read_input_tokens", 0) or 0)
    return data, Usage(int(getattr(u, "prompt_tokens", 0) or 0), int(getattr(u, "completion_tokens", 0) or 0), cached)


def _is_retryable(e: Exception) -> bool:
    if type(e).__name__ in _RETRYABLE_NAMES:
        return True
    code = getattr(e, "status_code", None)
    return isinstance(code, int) and (code == 429 or code >= 500)


# ------------------------------------------------------------------------------------------- messages
def build_messages(system: str, task: str, sources: list[Source] | None, model: str, schema_hint: str | None) -> list[dict[str, Any]]:
    """Static first (system rules, schema, documents), dynamic last (the task), so providers can reuse the
    cached prefix (11.5)."""
    static = system + ("\n\nRespond with JSON matching the schema " + schema_hint + "." if schema_hint else "")
    docs = "\n\n".join(s.block() for s in (sources or []))
    cacheable = get_settings().llm_prompt_caching and _provider(model) == "anthropic"
    if cacheable:
        sys_content: Any = [{"type": "text", "text": static}]
        if docs:
            sys_content.append({"type": "text", "text": docs, "cache_control": {"type": "ephemeral"}})
        else:
            sys_content[0]["cache_control"] = {"type": "ephemeral"}
        return [{"role": "system", "content": sys_content}, {"role": "user", "content": task}]
    return [{"role": "system", "content": static + ("\n\n" + docs if docs else "")}, {"role": "user", "content": task}]


def _input_hash(prompt_key: str, messages: list[dict[str, Any]]) -> str:
    return hashlib.sha256((prompt_key + json.dumps(messages, sort_keys=True, default=str)).encode()).hexdigest()


# ------------------------------------------------------------------------------------------- logging
def _record(run_id: str | None, purpose: str, role: str, model: str, version: str, temperature: float, usage: Usage, latency_ms: int,
            cost_usd: float, request_hash: str, ok: bool, cache_hit: bool, error: str | None) -> str | None:
    try:
        from app.db import get_engine
        from app.models import LlmCall
        from app.logctx import current_request_actor
        cid = uuid.uuid4().hex
        user_id, project_id = current_request_actor()
        row = dict(id=cid, run_id=run_id, user_id=user_id, project_id=project_id, purpose=purpose, role=role, model=model,
                 prompt_version=version, temperature=temperature,
                   top_p=get_settings().llm_top_p, cached_tokens=usage.cached_tokens, tokens_in=usage.tokens_in,
                   tokens_out=usage.tokens_out, latency_ms=latency_ms, cost_usd=cost_usd, request_hash=request_hash,
                   response_ok=ok, cache_hit=cache_hit, error=(error or None) and error[:2000])
        engine = get_engine()
        if engine.dialect.name != "sqlite":
            _insert_llm_call(engine, LlmCall, row)
            return cid
        # SQLite has one writer. The calling request usually holds an open write transaction while it calls the
        # model, so a second connection cannot insert until that request commits. Write from a helper thread that
        # retries until the lock frees; wait briefly so the row is normally there when this returns.
        t = threading.Thread(target=_insert_llm_call_retrying, args=(engine, LlmCall, row), daemon=True, name="llm-calls-writer")
        t.start()
        t.join(SQLITE_RECORD_WAIT_SECONDS)
        return cid
    except Exception:  # broad-except: audit-row write must never fail the LLM call it describes; logged with stack
        log.exception("could not record llm_calls row")
        return None


SQLITE_RECORD_WAIT_SECONDS = 0.05
SQLITE_RECORD_RETRY_SECONDS = 1800          # demo load runs every agent in one transaction; with an LLM that takes minutes
# One waiting writer at a time: each attempt holds a pooled connection for the busy timeout, so many queued rows
# (a demo load makes dozens of calls inside one transaction) would otherwise drain the pool and starve the request.
_SQLITE_WRITER_LOCK = threading.Lock()


def _insert_llm_call(engine: Any, model_cls: Any, row: dict[str, Any]) -> None:
    from sqlalchemy.orm import sessionmaker
    with sessionmaker(engine)() as db:
        db.add(model_cls(**row))
        db.commit()


def _insert_llm_call_retrying(engine: Any, model_cls: Any, row: dict[str, Any]) -> None:
    from sqlalchemy.exc import OperationalError
    deadline = time.monotonic() + SQLITE_RECORD_RETRY_SECONDS
    with _SQLITE_WRITER_LOCK:
        _insert_retry_loop(engine, model_cls, row, deadline, OperationalError)


def _insert_retry_loop(engine: Any, model_cls: Any, row: dict[str, Any], deadline: float, operational_error: type[Exception]) -> None:
    while True:
        try:
            _insert_llm_call(engine, model_cls, row)
            return
        except operational_error as e:
            if "locked" not in str(e).lower() or time.monotonic() >= deadline:
                log.exception("could not record llm_calls row %s", row["id"])
                return
            time.sleep(0.25)
        except Exception:
            log.exception("could not record llm_calls row %s", row["id"])
            return


def _call_model(pr: Prompt, model: str, messages: list[dict[str, Any]], model_cls: Any, params: dict[str, Any], temp: float,
                req_hash: str, ck: str, run_id: str | None, cacheable: bool, attempts: list[dict[str, Any]],
                t0: float) -> tuple[LLMResult | None, str | None]:
    """One model with retries and jittered backoff: (result, None) on success, (None, error) when it gave up."""
    err: str | None = None
    for i in range(get_settings().llm_max_retries + 1):
        try:
            with _slot(_provider(model)):
                data, usage = _active_transport()(model, messages, model_cls, params)
            if model_cls is not None and not isinstance(data, model_cls):
                data = model_cls.model_validate(data)
            ms = int((time.perf_counter() - t0) * 1000)
            c = costs.cost(model, usage.tokens_in, usage.tokens_out, usage.cached_tokens)
            cid = _record(run_id, pr.name, pr.role, model, pr.version, temp, usage, ms, c.usd, req_hash, True, False, None)
            log.info("llm call %s on %s: %d tokens in (%d cached), %d out, cost $%.5f%s, %d ms", pr.key, model, usage.tokens_in,
                     usage.cached_tokens, usage.tokens_out, c.usd, "" if c.known else " (price not entered)", ms)
            if cacheable and temp == 0.0:
                cache.put(ck, {"data": data.model_dump() if model_cls else data})
            return LLMResult(data, model, pr.name, pr.version, pr.role, temp, usage.tokens_in, usage.tokens_out, usage.cached_tokens,
                             ms, c.usd, c.known, False, cid, attempts), None
        except ValidationError as e:                        # instructor already made its one repair attempt
            err = f"validation: {e.errors()[0].get('msg') if e.errors() else e}"
            break
        except LLMFailed as e:
            if type(e).__name__ == "ReplayMiss":   # X-04: a miss is reported, logged and never retried
                _record(run_id, pr.name, pr.role, model, pr.version, temp, Usage(), 0, 0.0, req_hash, False, False, str(e))
            raise
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if type(e).__name__ in ("InstructorRetryException",):
                break
            if not _is_retryable(e) or i == get_settings().llm_max_retries:
                break
            time.sleep(min(30.0, (2 ** i) * 0.5) * (0.5 + random.random()))        # jittered exponential backoff
    return None, err


# ------------------------------------------------------------------------------------------- main entry
def complete(prompt_name: str, variables: dict[str, Any] | None = None, *, sources: list[Source] | None = None, run_id: str | None = None,
             version: str | None = None, cacheable: bool = True, temperature: float | None = None) -> LLMResult:
    """Render the prompt, call the role's models in order, validate, log and return. Raises LLMUnavailable
    when no model may be called (callers fall back to rules) and LLMFailed when all candidates fail."""
    pr = registry.get(prompt_name, version)
    if not activities.is_on(pr.name):
        raise LLMUnavailable(f"The AI is switched off for {pr.name.split('.', 1)[0]} in the admin console.")
    chain = candidates(pr.role, activities.model_for(pr.name))
    if not chain:
        raise LLMUnavailable(f"No model available for role {pr.role} (mode={mode()}).")
    system, task = pr.render(variables or {})
    model_cls = SCHEMAS.get(pr.response_model) if pr.response_model else None
    if pr.response_model and model_cls is None:
        raise LLMFailed(f"Prompt {pr.key} names unknown response model {pr.response_model}")
    temp = pr.temperature if temperature is None else temperature
    params = {"temperature": temp, "top_p": get_settings().llm_top_p, "seed": get_settings().llm_seed}
    attempts: list[dict[str, Any]] = []
    for model in chain:
        messages = build_messages(system, task, sources, model, model_cls.__name__ if model_cls else None)
        req_hash = _input_hash(pr.key + "|" + model, messages)
        ck = cache.key(pr.role, model, pr.version, req_hash)
        if cacheable and temp == 0.0 and mode() != "replay":
            hit = cache.get(ck)
            if hit is not None:
                data = model_cls.model_validate(hit["data"]) if model_cls else hit["data"]
                cid = _record(run_id, pr.name, pr.role, model, pr.version, temp, Usage(), 0, 0.0, req_hash, True, True, None)
                return LLMResult(data, model, pr.name, pr.version, pr.role, temp, cache_hit=True, call_id=cid, attempts=attempts)
        t0 = time.perf_counter()
        result, err = _call_model(pr, model, messages, model_cls, params, temp, req_hash, ck, run_id, cacheable, attempts, t0)
        if result is not None:
            return result
        ms = int((time.perf_counter() - t0) * 1000)
        _record(run_id, pr.name, pr.role, model, pr.version, temp, Usage(), ms, 0.0, req_hash, False, False, err)
        attempts.append({"model": model, "error": err})
        log.warning("llm %s on %s failed: %s%s", pr.key, model, err, "; trying next model" if model != chain[-1] else "")
    raise LLMFailed(f"{pr.name}: every model failed ({'; '.join(a['model'] + ': ' + str(a['error']) for a in attempts)})")


def try_complete(prompt_name: str, variables: dict[str, Any] | None = None, **kw: Any) -> LLMResult | None:
    """`complete()` that returns None instead of raising, for callers with a deterministic fallback."""
    try:
        return complete(prompt_name, variables, **kw)
    except (LLMUnavailable, LLMFailed, KeyError) as e:
        if not isinstance(e, LLMUnavailable):
            log.warning("%s", e)
        return None


def consistent(prompt_name: str, variables: dict[str, Any] | None = None, runs: int | None = None, **kw: Any) -> tuple[list[LLMResult], float]:
    """Self-consistency (11.2): run a critical extraction N times (cache bypassed after the first) and return the
    results with the share of runs that agree with the first. Disagreement lowers confidence."""
    n = max(1, runs or get_settings().llm_self_consistency_runs)
    out = [complete(prompt_name, variables, **kw)]
    for _ in range(n - 1):
        out.append(complete(prompt_name, variables, **{**kw, "cacheable": False}))
    first = out[0].data.model_dump() if isinstance(out[0].data, BaseModel) else out[0].data
    agree = sum(1 for r in out if (r.data.model_dump() if isinstance(r.data, BaseModel) else r.data) == first) / len(out)
    return out, agree


def merge_meta(results: list[LLMResult], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Sum several calls into one envelope run_meta (8.1)."""
    m = dict(base or {"models": [], "tokens_in": 0, "tokens_out": 0, "cached_tokens": 0, "cost_usd": 0.0, "latency_ms": 0,
                      "temperature": 0.0, "prompt_versions": {}})
    for r in results:
        if r.model not in m["models"]:
            m["models"].append(r.model)
        m["tokens_in"] += r.tokens_in
        m["tokens_out"] += r.tokens_out
        m["cached_tokens"] += r.cached_tokens
        m["cost_usd"] = round(m["cost_usd"] + r.cost_usd, 6)
        m["prompt_versions"][r.prompt] = r.prompt_version
    return m


def status() -> dict[str, Any]:
    """GET /settings/models: mode, model per role, availability, budget, prices."""
    roles = {r: {"cloud": _cloud_model(r), "local": _local_model(r), "available": available(r), "candidates": candidates(r)}
             for r in registry.ROLES}
    return {"mode": mode(), "roles": roles, "budget_usd": budget_cap(), "spent_usd_month": round(month_to_date_cost(), 4),
            "budget_state": budget_state(), "prices": costs.status(), "prompt_caching": get_settings().llm_prompt_caching}
