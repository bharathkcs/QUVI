"""LangGraph conductor graphs (spec 8.3).

Two parent graphs, persisted with a checkpointer so a restart resumes from the last completed node:

  package graph (thread_id "package:<id>")
      unseal -> vendor_checks (A2 per bidder) -> level (A3) -> await_award [interrupt] -> award -> start_items
  item graph (thread_id "item:<id>")
      [start] -> submittal_review (A4) -> lead_time (A5) -> risk (A7) -> alternatives (A8, only when p_late >= trigger)

The graph decides the order; each node is a small function that calls the existing handler in
`workflow.py` (which runs the agent, records the run, persists the normalised rows and stamps the passport).
User decisions use `interrupt()`; `POST /decisions` resumes the package thread with `Command(resume=...)`.

Checkpointer: SqliteSaver (separate file next to a SQLite database, so it never contends for the app's write
lock), PostgresSaver for PostgreSQL (tables created once with setup()), InMemorySaver otherwise.

Node policy: 3 attempts with exponential backoff for network and LLM errors (RetryPolicy); every node runs
inside a savepoint, so a retried node starts clean; every node writes a step line (node, start, end, outcome)
into the agent_runs it created, or a CONDUCTOR_STEP outbox row when it created none.

Known limit: the checkpoint store and the application database commit separately. A crash between the two
can leave a checkpoint ahead of the data; the outbox sweeper re-dispatches the event, which restarts the
item graph from its entry node (agent runs are idempotent per event), so data is never skipped.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any, Protocol, TypedDict, TypeVar

from langchain_core.runnables import RunnableConfig  # resolved at runtime: LangGraph reads the node's `config` hint
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import DB_ERRORS, DRIVER_ERRORS
from app.models import AgentRun, Item, Package, Project, User, now

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.types import Command, RetryPolicy

_M = TypeVar("_M")


class _NodeFn(Protocol):
    """A LangGraph node that also receives the run config (matches StateGraph.add_node's config-taking overload)."""

    def __call__(self, state: Any, config: RunnableConfig) -> dict[str, Any]: ...

log = logging.getLogger("conductor.graphs")

_lock = threading.RLock()
_saver: BaseCheckpointSaver[Any] | None = None
_saver_url: str | None = None
_compiled: dict[str, Any] = {}
_CTX: dict[str, dict[str, Any]] = {}            # thread_id -> {"db": Session, "event": str | None}


# ---------------------------------------------------------------------------------------------- state
class PackageState(TypedDict, total=False):
    project_id: str
    package_id: str
    actor: str
    labels: dict[str, Any]
    level_run_id: str | None
    recommended: str | None
    award: dict[str, Any] | None
    status: str


class ItemState(TypedDict, total=False):
    project_id: str
    item_id: str
    start: str                       # submittal | lead_time | risk | alternatives
    trigger: str
    today: str | None
    spec_id: str | None
    sub_id: str | None
    a4_run_id: str | None
    a5_run_id: str | None
    a5_status: str | None
    a7_run_id: str | None
    p_late: float | None
    a8_run_id: str | None


# ---------------------------------------------------------------------------------------------- checkpointer
def checkpointer() -> BaseCheckpointSaver[Any]:
    global _saver, _saver_url
    url = get_settings().database_url
    with _lock:
        if _saver is not None and _saver_url == url:
            return _saver
        _compiled.clear()
        _saver, _saver_url = _make_saver(url), url
        return _saver


def _make_saver(url: str) -> BaseCheckpointSaver[Any]:
    try:
        if url.startswith("sqlite:///") and ":memory:" not in url:
            import sqlite3

            from langgraph.checkpoint.sqlite import SqliteSaver
            path = url[len("sqlite:///"):]
            sqlite_conn = sqlite3.connect(f"{path}-langgraph.sqlite", check_same_thread=False)
            return SqliteSaver(sqlite_conn)
        if url.startswith("postgresql"):
            import psycopg
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row
            pg_conn = psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://"), autocommit=True, prepare_threshold=0,
                                      row_factory=dict_row)
            saver = PostgresSaver(pg_conn)
            saver.setup()
            return saver
    except DRIVER_ERRORS:
        log.exception("durable checkpointer unavailable; using in-memory checkpoints")
    from langgraph.checkpoint.memory import InMemorySaver
    return InMemorySaver()


def reset() -> None:
    """Drop the compiled graphs and the checkpointer (tests: simulate a process restart)."""
    global _saver, _saver_url
    with _lock:
        _compiled.clear()
        conn = getattr(_saver, "conn", None)          # Sqlite/Postgres savers hold a DBAPI connection; InMemorySaver none
        if conn is not None and hasattr(conn, "close"):
            try:
                conn.close()
            except DRIVER_ERRORS:
                log.warning("could not close the checkpointer connection", exc_info=True)
        _saver, _saver_url = None, None


# ---------------------------------------------------------------------------------------------- node plumbing
def _retryable(e: Exception) -> bool:
    from app.llm.router import LLMFailed
    if isinstance(e, (ConnectionError, TimeoutError, LLMFailed)):
        return True
    try:
        import httpx
        if isinstance(e, httpx.TransportError):
            return True
    except ImportError:
        pass
    return False


def _retry() -> RetryPolicy:
    from langgraph.types import RetryPolicy
    return RetryPolicy(max_attempts=3, initial_interval=0.2, backoff_factor=2.0, max_interval=5.0, retry_on=_retryable)


def _node(name: str, fn: Callable[[Session, Any], dict[str, Any] | None], savepoint: bool = True) -> _NodeFn:
    """Wrap a node: execution context for workflow handlers, savepoint, retry-safe, step log."""
    def run(state: Any, config: RunnableConfig) -> dict[str, Any]:
        from langgraph.errors import GraphBubbleUp

        from app.conductor import workflow as wf
        thread = config["configurable"]["thread_id"]
        ctx = _CTX[thread]
        db: Session = ctx["db"]
        start = now()
        toks = (wf.IN_GRAPH.set(thread), wf.CURRENT_NODE.set({"node": name, "thread": thread, "start": start}),
                wf.NODE_RUNS.set([]), wf.CURRENT_EVENT.set(ctx.get("event")))
        outcome = "done"
        try:
            if savepoint:
                with db.begin_nested():
                    out = fn(db, state) or {}
            else:
                out = fn(db, state) or {}
            return out
        except GraphBubbleUp:                       # interrupt(): waiting for the user
            outcome = "waiting_for_you"
            raise
        except Exception as e:
            outcome = f"failed: {type(e).__name__}: {e}"[:300]
            raise
        finally:
            runs = wf.NODE_RUNS.get() or []
            end = now().isoformat(timespec="milliseconds")
            for r in runs:
                steps = list(r.steps or [])
                if steps:
                    steps[-1] = {**steps[-1], "end": end, "outcome": steps[-1].get("outcome") if outcome == "done" else outcome}
                r.steps = steps
            project = db.get(Project, state.get("project_id")) if state.get("project_id") else None
            if not runs:
                try:
                    wf.durable_step(db, project, name, outcome, start=start)
                except DB_ERRORS:
                    log.exception("could not write the step log for %s", name)
            wf._step(name, thread, outcome)
            wf.IN_GRAPH.reset(toks[0])
            wf.CURRENT_NODE.reset(toks[1])
            wf.NODE_RUNS.reset(toks[2])
            wf.CURRENT_EVENT.reset(toks[3])
    run.__name__ = name
    return run


def _load(db: Session, model: type[_M], key: Any) -> _M:
    """A row the graph state points at; a missing one stops the node with a clear error instead of a None crash."""
    obj = db.get(model, key)
    if obj is None:
        raise LookupError(f"{model.__name__} {key} no longer exists")
    return obj


def _proj(db: Session, st: Any) -> Project:
    return _load(db, Project, st["project_id"])


# ---------------------------------------------------------------------------------------------- package graph
def _p_unseal(db: Session, st: Any) -> dict[str, str]:
    from app.conductor import workflow as wf
    wf.unseal(db, _proj(db, st), _load(db, Package, st["package_id"]), st.get("actor", "beat"))
    return {"status": "unsealed"}


def _p_vendor_checks(db: Session, st: Any) -> dict[str, dict[str, str]]:
    from app.conductor import workflow as wf
    pkg = _load(db, Package, st["package_id"])
    labels = wf.run_a2_for_package(db, _proj(db, st), pkg, wf.open_bids(db, pkg))
    return {"labels": labels}


def _p_level(db: Session, st: Any) -> dict[str, Any]:
    from app.conductor import workflow as wf
    pkg = _load(db, Package, st["package_id"])
    run = wf.run_a3(db, _proj(db, st), pkg, st.get("labels") or None)
    rec = (run.envelope or {}).get("result", {}).get("recommended") if run is not None else None
    return {"level_run_id": run.id if run is not None else None, "recommended": (rec or {}).get("vendor"),
            "status": "leveled" if run is not None else "not_leveled"}


def _route_after_level(st: Any) -> str:
    return "await_award" if st.get("recommended") else "__end__"


def _p_await_award(db: Session, st: Any) -> dict[str, Any]:
    from langgraph.types import interrupt
    pkg = _load(db, Package, st["package_id"])
    choice = interrupt({"decision": "award", "package_code": pkg.code, "recommended": st.get("recommended")})
    return {"award": choice, "status": "award_decided"}


def _p_award(db: Session, st: Any) -> dict[str, str]:
    from app.conductor import workflow as wf
    a = st.get("award") or {}
    proj, pkg = _proj(db, st), _load(db, Package, st["package_id"])
    user = _load(db, User, a.get("user_id") or proj.created_by)
    wf.ensure_fresh_vendor_checks(db, proj, pkg, a["vendor"])                       # BR-12
    wf.on_award_confirmed(db, proj, pkg, a["vendor"], a.get("reason"), user)         # AWARD_CONFIRMED (stamped)
    return {"status": "awarded"}


def _p_start_items(db: Session, st: Any) -> dict[str, str]:
    proj = _proj(db, st)
    for it in db.scalars(select(Item).where(Item.package_id == st["package_id"])):
        run_item(db, proj, it, "lead_time")
    return {"status": "items_started"}


def package_graph() -> Any:
    with _lock:
        if "package" in _compiled:
            return _compiled["package"]
        from langgraph.graph import END, START, StateGraph
        g = StateGraph(PackageState)
        rp = _retry()
        g.add_node("unseal", _node("unseal", _p_unseal), retry_policy=rp)
        g.add_node("vendor_checks", _node("vendor_checks", _p_vendor_checks), retry_policy=rp)
        g.add_node("level", _node("level", _p_level), retry_policy=rp)
        g.add_node("await_award", _node("await_award", _p_await_award, savepoint=False))
        g.add_node("award", _node("award", _p_award), retry_policy=rp)
        g.add_node("start_items", _node("start_items", _p_start_items), retry_policy=rp)
        g.add_edge(START, "unseal")
        g.add_edge("unseal", "vendor_checks")
        g.add_edge("vendor_checks", "level")
        g.add_conditional_edges("level", _route_after_level, {"await_award": "await_award", "__end__": END})
        g.add_edge("await_award", "award")
        g.add_edge("award", "start_items")
        g.add_edge("start_items", END)
        _compiled["package"] = g.compile(checkpointer=checkpointer())
        return _compiled["package"]


# ---------------------------------------------------------------------------------------------- item graph
def _today(st: Any) -> date | None:
    return date.fromisoformat(st["today"]) if st.get("today") else None


def _trigger(st: Any, node: str) -> str:
    return st.get("trigger", "event") if st.get("start") == node else "event"


def _i_submittal(db: Session, st: Any) -> dict[str, str | None]:
    from app.conductor import workflow as wf
    from app.models import Document
    item = _load(db, Item, st["item_id"])
    run = wf.on_submittal_received(db, _proj(db, st), item, _load(db, Document, st["spec_id"]), _load(db, Document, st["sub_id"]),
                                   trigger=_trigger(st, "submittal"))
    return {"a4_run_id": run.id if run is not None else None}


def _i_lead_time(db: Session, st: Any) -> dict[str, str | None]:
    from app.conductor import workflow as wf
    run = wf.on_lead_time_needed(db, _proj(db, st), _load(db, Item, st["item_id"]), trigger=_trigger(st, "lead_time"), today=_today(st))
    return {"a5_run_id": run.id if run is not None else None, "a5_status": run.status if run is not None else None}


def _i_risk(db: Session, st: Any) -> dict[str, Any]:
    from app.conductor import workflow as wf
    env = wf.on_risk_needed(db, _proj(db, st), _load(db, Item, st["item_id"]), trigger=_trigger(st, "risk"), today=_today(st))
    if env is None:
        return {"a7_run_id": None, "p_late": None}
    return {"a7_run_id": env.run_id, "p_late": env.result.get("p_late") if env.status == "ok" else None}


def _i_alternatives(db: Session, st: Any) -> dict[str, str | None]:
    from app.conductor import workflow as wf
    item = _load(db, Item, st["item_id"])
    if st.get("start") == "alternatives":
        run = wf.on_alternatives_needed(db, _proj(db, st), item, trigger=st.get("trigger", "event"))
        return {"a8_run_id": run.id if run is not None else None}
    wf.on_risk_updated(db, _proj(db, st), item, {"p_late": st.get("p_late") or 0})
    r = wf.latest_run(db, st["project_id"], "A8", f"item:{item.code}")
    return {"a8_run_id": r.id if r is not None else None}


def _from_start(st: Any) -> str:
    return {"submittal": "submittal_review", "lead_time": "lead_time", "risk": "risk", "alternatives": "alternatives"}[st["start"]]


def _after_lead_time(st: Any) -> str:
    return "risk" if st.get("a5_run_id") and st.get("a5_status") != "insufficient_data" else "__end__"


def _after_risk(st: Any) -> str:
    if st.get("p_late") is None:
        return "__end__"
    from app import runtime_config
    return "alternatives" if st["p_late"] >= float(runtime_config.get(None, "agents.A8.trigger_p_late")) else "__end__"


def item_graph() -> Any:
    with _lock:
        if "item" in _compiled:
            return _compiled["item"]
        from langgraph.graph import END, START, StateGraph
        g = StateGraph(ItemState)
        rp = _retry()
        g.add_node("submittal_review", _node("submittal_review", _i_submittal), retry_policy=rp)
        g.add_node("lead_time", _node("lead_time", _i_lead_time), retry_policy=rp)
        g.add_node("risk", _node("risk", _i_risk), retry_policy=rp)
        g.add_node("alternatives", _node("alternatives", _i_alternatives), retry_policy=rp)
        g.add_conditional_edges(START, _from_start, ["submittal_review", "lead_time", "risk", "alternatives"])
        g.add_edge("submittal_review", "lead_time")
        g.add_conditional_edges("lead_time", _after_lead_time, {"risk": "risk", "__end__": END})
        g.add_conditional_edges("risk", _after_risk, {"alternatives": "alternatives", "__end__": END})
        g.add_edge("alternatives", END)
        _compiled["item"] = g.compile(checkpointer=checkpointer())
        return _compiled["item"]


# ---------------------------------------------------------------------------------------------- entry points
def enabled() -> bool:
    import os
    return os.getenv("CONDUCTOR_GRAPHS", "on") != "off"


def _invoke(graph_fn: Callable[[], Any], thread: str, db: Session, payload: dict[str, Any] | Command[Any]) -> dict[str, Any] | None:
    from app.conductor import workflow as wf
    try:
        graph = graph_fn()
    except Exception:
        log.exception("LangGraph unavailable; running the event chain without graphs")
        return None
    cfg = {"configurable": {"thread_id": thread}, "recursion_limit": 50}
    prev = _CTX.get(thread)
    _CTX[thread] = {"db": db, "event": wf.CURRENT_EVENT.get()}
    try:
        state: dict[str, Any] = graph.invoke(payload, cfg)
        return state
    finally:
        if prev is None:
            _CTX.pop(thread, None)
        else:
            _CTX[thread] = prev


def run_package(db: Session, project: Project, pkg: Package, actor: str = "beat") -> dict[str, Any] | None:
    """BID_DEADLINE_PASSED. Returns the graph state (paused at await_award when there is a recommendation),
    or None when graphs are switched off / unavailable (the caller then runs the plain chain)."""
    if not enabled():
        return None
    return _invoke(package_graph, f"package:{pkg.id}", db, {"project_id": project.id, "package_id": pkg.id, "actor": actor, "labels": {},
                                                             "level_run_id": None, "recommended": None, "award": None, "status": "new"})


def run_item(db: Session, project: Project, item: Item, start: str, trigger: str = "event", today: date | None = None,
             spec_id: str | None = None, sub_id: str | None = None) -> dict[str, Any] | None:
    if not enabled():
        return None
    return _invoke(item_graph, f"item:{item.id}", db, {
        "project_id": project.id, "item_id": item.id, "start": start, "trigger": trigger, "today": today.isoformat() if today else None,
        "spec_id": spec_id, "sub_id": sub_id, "a4_run_id": None, "a5_run_id": None, "a5_status": None, "a7_run_id": None,
        "p_late": None, "a8_run_id": None})


def pending_award(pkg: Package) -> dict[str, Any] | None:
    """The interrupt payload if the package thread is waiting at await_award."""
    if not enabled():
        return None
    try:
        snap = package_graph().get_state({"configurable": {"thread_id": f"package:{pkg.id}"}})
    except Exception:  # broad-except: LangGraph boundary; a broken checkpoint must not break the package page
        log.exception("could not read the award interrupt for package %s", pkg.id)
        return None
    if snap and "await_award" in (snap.next or ()):
        for t in snap.tasks or ():
            for i in getattr(t, "interrupts", ()) or ():
                payload: dict[str, Any] = i.value
                return payload
        return {"decision": "award"}
    return None


def resume_award(db: Session, project: Project, pkg: Package, vendor: str, reason: str | None, user: User) -> bool:
    """POST /decisions (award or choose another vendor): resume the paused package thread. Returns False when
    no thread is waiting (e.g. the comparison was re-run by hand), so the caller confirms directly."""
    if pending_award(pkg) is None:
        return False
    from langgraph.types import Command
    _invoke(package_graph, f"package:{pkg.id}", db, Command(resume={"vendor": vendor, "reason": reason, "user_id": user.id}))
    return True


def thread_state(thread_id: str) -> dict[str, Any]:
    """For the Activity log / tests: values and next nodes of a thread."""
    g = package_graph() if thread_id.startswith("package:") else item_graph()
    snap = g.get_state({"configurable": {"thread_id": thread_id}})
    return {"values": dict(snap.values or {}), "next": list(snap.next or ())}


def latest_runs_for(db: Session, project_id: str, thread_id: str) -> list[AgentRun]:
    return list(db.scalars(select(AgentRun).where(AgentRun.project_id == project_id, AgentRun.trigger_ref == thread_id)))
