"""W13: bounded query counts on the read endpoints the home and item screens poll, plus the helpers behind them.

An N+1 shows up as a query count that grows with the number of items. Each list test measures the endpoint on the demo
project, adds EXTRA_ITEMS items (each with its own A5 and A7 runs, cloned from a demo item), measures again and requires
the same count. Fixed ceilings catch a regression on the single-object endpoints.
"""
from __future__ import annotations

import copy
import dataclasses
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import SQLITE_POOL_SIZE, get_engine, sqlite_pool_options
from app.deps import LAST_SEEN_RESOLUTION, _last_seen_stale
from app.main import app
from app.models import AgentRun, Item
from tests.query_counter import count_queries

EXTRA_ITEMS = 20
# Ceilings measured on the demo project after the W13 fixes (items 5, packages 4, critical path 8, answer 6, risk 5),
# with a little headroom so an unrelated extra lookup does not fail the suite; an N+1 over EXTRA_ITEMS would not fit.
MAX_QUERIES = {"items": 8, "packages": 6, "critical_path": 11, "answer": 9, "item_risk": 8}


@pytest.fixture(scope="module")
def c() -> Any:
    with TestClient(app) as client:
        r = client.post("/api/v1/identify", json={"name": "Perf Tester", "email": "perf-queries@example.com"})
        assert r.status_code == 200, r.text
        yield client


@pytest.fixture(scope="module")
def demo(c: TestClient) -> dict[str, Any]:
    r = c.post("/api/v1/demo/load?mode=live")
    assert r.status_code == 200, r.text
    pid = r.json()["project_id"]
    packages = c.get(f"/api/v1/projects/{pid}/packages").json()
    items = c.get(f"/api/v1/projects/{pid}/items").json()
    risk_item = next(i for i in items if i["risk"] and i["required_on_site"])
    return {"pid": pid, "package_id": packages[0]["id"], "risk_item_id": risk_item["id"]}


def _paths(demo: dict[str, Any]) -> dict[str, str]:
    pid = demo["pid"]
    return {"items": f"/api/v1/projects/{pid}/items", "packages": f"/api/v1/projects/{pid}/packages",
            "critical_path": f"/api/v1/projects/{pid}/critical-path",
            "answer": f"/api/v1/packages/{demo['package_id']}/answer", "item_risk": f"/api/v1/items/{demo['risk_item_id']}/risk"}


def _queries(c: TestClient, path: str) -> int:
    c.get(path)                                       # warm: the first call may stamp last_seen_at once
    with count_queries() as q:
        r = c.get(path)
    assert r.status_code == 200, r.text
    return q.count


def _clone_items(project_id: str, template_item_id: str, n: int) -> None:
    """n more items like the template, each with copies of the template's latest A5 and A7 runs."""
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        tpl = db.get(Item, template_item_id)
        assert tpl is not None
        runs = {prefix: db.scalar(select(AgentRun).where(AgentRun.project_id == project_id, AgentRun.subject_key == f"item:{tpl.code}",
                                                         AgentRun.agent.like(f"{prefix}%")).order_by(AgentRun.started_at.desc()).limit(1))
                for prefix in ("A5", "A7")}
        assert all(runs.values()), "the template item needs A5 and A7 runs"
        for k in range(n):
            code = f"PERF-{k:02d}"
            db.add(Item(project_id=project_id, package_id=tpl.package_id, code=code, name=f"{tpl.name} copy {k}",
                        required_on_site=tpl.required_on_site, total_float_days=tpl.total_float_days, category=tpl.category,
                        quoted_lead_time_weeks=tpl.quoted_lead_time_weeks, ship_mode=tpl.ship_mode, lane_code=tpl.lane_code,
                        route=tpl.route, origin_city=tpl.origin_city, is_import=tpl.is_import))
            for run in runs.values():
                assert run is not None
                db.add(AgentRun(project_id=project_id, subject_key=f"item:{code}", agent=run.agent, trigger=run.trigger,
                                status=run.status, envelope=copy.deepcopy(run.envelope)))
        db.commit()


@pytest.fixture(scope="module")
def counts(c: TestClient, demo: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Query count per endpoint on the demo project, then again after EXTRA_ITEMS more items."""
    paths = _paths(demo)
    before = {k: _queries(c, p) for k, p in paths.items()}
    _clone_items(demo["pid"], demo["risk_item_id"], EXTRA_ITEMS)
    n_items = len(c.get(paths["items"]).json())
    assert n_items >= EXTRA_ITEMS + 1
    after = {k: _queries(c, p) for k, p in paths.items()}
    return {k: (before[k], after[k]) for k in paths}


@pytest.mark.parametrize("endpoint", ["items", "critical_path", "packages"])
def test_list_query_count_does_not_grow_with_items(counts: dict[str, tuple[int, int]], endpoint: str) -> None:
    before, after = counts[endpoint]
    assert after == before, f"{endpoint}: {before} queries with the demo items, {after} after {EXTRA_ITEMS} more (N+1)"


@pytest.mark.parametrize("endpoint", sorted(MAX_QUERIES))
def test_read_endpoint_query_count_is_bounded(counts: dict[str, tuple[int, int]], endpoint: str) -> None:
    assert max(counts[endpoint]) <= MAX_QUERIES[endpoint], counts[endpoint]


def test_items_list_runs_one_agent_run_query(c: TestClient, demo: dict[str, Any], counts: dict[str, tuple[int, int]]) -> None:
    with count_queries() as q:
        assert c.get(_paths(demo)["items"]).status_code == 200
    assert sum("agent_runs" in s for s in q.statements) == 1, q.report()


def test_latest_runs_matches_latest_run_per_subject(demo: dict[str, Any], counts: dict[str, tuple[int, int]]) -> None:
    from app.conductor.workflow import latest_run, latest_runs
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        codes = [i.code for i in db.scalars(select(Item).where(Item.project_id == demo["pid"]))]
        # an older and a newer run for one subject: the batch must pick the newest, like latest_run
        subject = f"item:{codes[0]}"
        old = AgentRun(project_id=demo["pid"], subject_key=subject, agent="A7", status="ok", envelope={"status": "ok", "result": {}},
                       started_at=datetime.now(timezone.utc) - timedelta(days=30))
        new = AgentRun(project_id=demo["pid"], subject_key=subject, agent="A7", status="ok", envelope={"status": "ok", "result": {}},
                       started_at=datetime.now(timezone.utc) + timedelta(days=1))
        db.add_all([old, new])
        db.flush()
        for prefix in ("A5", "A7", "A4"):
            keys = [f"item:{code}" for code in codes] + ["item:NO-SUCH-ITEM"]
            batch = latest_runs(db, demo["pid"], prefix, keys)
            for key in keys:
                one = latest_run(db, demo["pid"], prefix, key)
                assert (batch.get(key).id if batch.get(key) else None) == (one.id if one else None), (prefix, key)
        assert latest_runs(db, demo["pid"], "A7", [subject])[subject].id == new.id
        assert latest_runs(db, demo["pid"], "A7", []) == {}
        db.rollback()


def test_hot_indexes_exist() -> None:
    from app.models.indexes import HOT_INDEXES
    insp = inspect(get_engine())
    for ix in HOT_INDEXES:
        assert ix.table is not None
        names = {i["name"] for i in insp.get_indexes(ix.table.name)}
        assert ix.name in names, f"{ix.name} missing on {ix.table.name}"


def test_agent_run_lookup_uses_the_index_on_sqlite(demo: dict[str, Any]) -> None:
    engine = get_engine()
    if engine.dialect.name != "sqlite":
        pytest.skip("EXPLAIN QUERY PLAN output is SQLite-specific")
    with Session(engine) as db:
        plan = " ".join(str(r[-1]) for r in db.connection().exec_driver_sql(
            "EXPLAIN QUERY PLAN SELECT id FROM agent_runs WHERE project_id = ? AND subject_key = ? ORDER BY started_at DESC LIMIT 1",
            (demo["pid"], "item:X")))
    assert "ix_agent_runs_project_subject_started" in plan, plan


def test_reads_do_not_write_last_seen_every_request(c: TestClient, demo: dict[str, Any]) -> None:
    path = _paths(demo)["packages"]
    c.get(path)
    with count_queries() as q:
        for _ in range(3):
            assert c.get(path).status_code == 200
    assert not [s for s in q.statements if s.lstrip().upper().startswith("UPDATE USERS")], q.report()


def test_last_seen_stale_resolution() -> None:
    at = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    assert _last_seen_stale(None, at)
    assert not _last_seen_stale(at - LAST_SEEN_RESOLUTION / 2, at)
    assert _last_seen_stale(at - LAST_SEEN_RESOLUTION, at)
    assert _last_seen_stale((at - 2 * LAST_SEEN_RESOLUTION).replace(tzinfo=None), at)     # SQLite returns naive UTC
    assert not _last_seen_stale((at - LAST_SEEN_RESOLUTION / 2).replace(tzinfo=None), at)


def test_sqlite_file_pool_never_caps_connections() -> None:
    assert sqlite_pool_options("sqlite:///some/file.db") == {"pool_size": SQLITE_POOL_SIZE, "max_overflow": -1}
    assert sqlite_pool_options("sqlite://") == {}
    assert sqlite_pool_options("sqlite:///:memory:") == {}
    assert sqlite_pool_options("postgresql+psycopg://u:p@h/db") == {}


def test_sqlite_pool_survives_more_concurrent_sessions_than_the_default_cap(tmp_path: Any) -> None:
    """The load-test failure: 50 requests each holding a connection and opening a side session drained the default
    5 + 10 pool. With the W13 options, 40 connections can be checked out at once without a timeout."""
    from sqlalchemy import create_engine, text

    from app.db import engine_options
    url = f"sqlite:///{tmp_path.as_posix()}/pool.db"
    engine = create_engine(url, **{**engine_options(url, pool_size=10), **sqlite_pool_options(url)}, pool_timeout=1)
    conns = [engine.connect() for _ in range(40)]
    try:
        assert all(conn.execute(text("select 1")).scalar() == 1 for conn in conns)
    finally:
        for conn in conns:
            conn.close()
        engine.dispose()


def test_demo_load_prebuilds_the_ask_index(demo: dict[str, Any]) -> None:
    """The first Ask on a new demo project must not build the retrieval index inside the request (W13)."""
    from app import services
    assert demo["pid"] in services._INDEX


def test_ask_cache_hit_does_not_load_run_envelopes(c: TestClient, demo: dict[str, Any]) -> None:
    body = {"project_id": demo["pid"], "question": "Why not Vendor B?"}
    assert c.post("/api/v1/ask", json=body).status_code == 200            # index current after this
    with count_queries() as q:
        assert c.post("/api/v1/ask", json=body).status_code == 200
    full_run_loads = [s for s in q.statements if "FROM agent_runs" in s and "agent_runs.envelope" in s]
    assert not full_run_loads, q.report()


def test_critical_path_memo_matches_a_fresh_computation(demo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.a7_delivery_risk import network as net
    from app.conductor import workflow
    from app.models import Project
    calls = {"n": 0}
    real = net.project_network

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(net, "project_network", counting)
    monkeypatch.setattr(workflow, "_NETWORK_CACHE", {})
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        project = db.get(Project, demo["pid"])
        first = workflow.critical_path(db, project)
        second = workflow.critical_path(db, project)
    assert calls["n"] == 1                                    # the second request reused the simulation
    assert first == second
    second["ranking"].clear()                                 # callers get copies: the cached result is untouched
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        assert workflow.critical_path(db, db.get(Project, demo["pid"]))["ranking"] == first["ranking"]


def test_critical_path_memo_key_changes_with_any_input(demo: dict[str, Any]) -> None:
    from datetime import date

    from app.conductor import workflow
    from app.models import Project
    today = date(2026, 12, 5)
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        parts = workflow._network_parts(db, db.get(Project, demo["pid"]), today, 200, simulate=False)
    key = workflow._network_key(parts, today, 200)
    assert workflow._network_key(parts, today, 200) == key
    assert workflow._network_key(parts, date(2026, 12, 6), 200) != key
    assert workflow._network_key(parts, today, 201) != key
    code = next(iter(parts["install_days"]))
    changed = {**parts, "install_days": {**parts["install_days"], code: 99.0}}
    assert workflow._network_key(changed, today, 200) != key
    first = next(iter(parts["inputs"].values()))
    moved = {**parts, "inputs": {**parts["inputs"], first.item_code: dataclasses.replace(first, total_float_days=(first.total_float_days or 0) + 7)}}
    assert workflow._network_key(moved, today, 200) != key


def test_postgres_pool_exceeds_the_request_threadpool() -> None:
    """Each sync request thread may hold one connection and briefly take a second (side session); the pool cannot
    starve while size + overflow is above the number of request threads (anyio's default limiter, 40)."""
    import anyio
    import anyio.to_thread

    from app.config import get_settings
    from app.db import PG_MAX_OVERFLOW, engine_options

    async def _threads() -> int:
        return int(anyio.to_thread.current_default_thread_limiter().total_tokens)

    opts = engine_options("postgresql+psycopg://u:p@h/db", pool_size=get_settings().db_pool_size)
    assert opts["pool_size"] + opts["max_overflow"] > anyio.run(_threads)
    assert opts["max_overflow"] == PG_MAX_OVERFLOW
