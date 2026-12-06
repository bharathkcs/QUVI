"""Prometheus text exposition 0.0.4 with the standard library only (W9; no prometheus_client runtime dependency).

In-process series (per worker process): HTTP request counts and a latency histogram labelled by the route TEMPLATE
(`/api/v1/projects/{project_id}`), never the raw path, so ids never become labels.
Database-derived series (read at scrape time, so they agree across workers): agent runs and durations by agent/status,
LLM calls and cost by model, and outbox depth (pending + in-flight rows)."""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AgentRun, LlmCall, OutboxEvent, OutboxMessage

log = logging.getLogger("pdesk.observability")
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
OUTBOX_OPEN_STATES = {"outbox_events": ("pending", "processing"), "outbox_messages": ("pending", "claimed")}
MS_PER_SECOND = 1000.0
LabelKey = tuple[tuple[str, str], ...]


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _labels(labels: LabelKey) -> str:
    return "{" + ",".join(f'{k}="{_escape(v)}"' for k, v in labels) + "}" if labels else ""


def _key(labels: Mapping[str, str]) -> LabelKey:
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


def _num(value: float) -> str:
    return repr(float(value)) if not float(value).is_integer() else str(int(value))


@dataclass
class _Histogram:
    buckets: list[int] = field(default_factory=lambda: [0] * len(LATENCY_BUCKETS))
    total: float = 0.0
    count: int = 0


class Registry:
    """Thread-safe counters and fixed-bucket histograms."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[LabelKey, float]] = {}
        self._hists: dict[str, dict[LabelKey, _Histogram]] = {}
        self._help: dict[str, str] = {}

    def describe(self, name: str, help_text: str) -> None:
        self._help[name] = help_text

    def inc(self, name: str, labels: Mapping[str, str], amount: float = 1.0) -> None:
        key = _key(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0.0) + amount

    def observe(self, name: str, labels: Mapping[str, str], seconds: float) -> None:
        key = _key(labels)
        with self._lock:
            hist = self._hists.setdefault(name, {}).setdefault(key, _Histogram())
            for i, bound in enumerate(LATENCY_BUCKETS):
                if seconds <= bound:
                    hist.buckets[i] += 1
            hist.total += seconds
            hist.count += 1

    def render(self) -> str:
        with self._lock:
            lines: list[str] = []
            for name, series in sorted(self._counters.items()):
                lines += self._header(name, "counter")
                lines += [f"{name}{_labels(k)} {_num(v)}" for k, v in sorted(series.items())]
            for name, hists in sorted(self._hists.items()):
                lines += self._header(name, "histogram")
                for key, hist in sorted(hists.items()):
                    lines += _histogram_lines(name, key, hist)
        return "\n".join(lines) + ("\n" if lines else "")

    def _header(self, name: str, kind: str) -> list[str]:
        help_text = self._help.get(name)
        return ([f"# HELP {name} {help_text}"] if help_text else []) + [f"# TYPE {name} {kind}"]


def _histogram_lines(name: str, key: LabelKey, hist: _Histogram) -> list[str]:
    out = [f"{name}_bucket{_labels(_key({**dict(key), 'le': repr(b)}))} {n}" for b, n in zip(LATENCY_BUCKETS, hist.buckets, strict=True)]
    out.append(f"{name}_bucket{_labels(_key({**dict(key), 'le': '+Inf'}))} {hist.count}")
    out.append(f"{name}_sum{_labels(key)} {_num(hist.total)}")
    out.append(f"{name}_count{_labels(key)} {hist.count}")
    return out


REGISTRY = Registry()
REGISTRY.describe("pdesk_http_requests_total", "HTTP requests by method, route template and status.")
REGISTRY.describe("pdesk_http_request_duration_seconds", "HTTP request latency by method and route template.")


def observe_request(method: str, route: str, status: int, seconds: float) -> None:
    REGISTRY.inc("pdesk_http_requests_total", {"method": method, "route": route, "status": str(status)})
    REGISTRY.observe("pdesk_http_request_duration_seconds", {"method": method, "route": route}, seconds)


# ------------------------------------------------------------------ database-derived series
def _gauge(name: str, kind: str, help_text: str, rows: Iterable[tuple[Mapping[str, str], float]]) -> list[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"]
    return lines + [f"{name}{_labels(_key(labels))} {_num(value)}" for labels, value in rows]


def outbox_depth(db: Session) -> dict[str, int]:
    """Rows still waiting to be delivered, per outbox table."""
    events = db.scalar(select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status.in_(OUTBOX_OPEN_STATES["outbox_events"])))
    messages = db.scalar(select(func.count()).select_from(OutboxMessage)
                         .where(OutboxMessage.status.in_(OUTBOX_OPEN_STATES["outbox_messages"])))
    return {"outbox_events": int(events or 0), "outbox_messages": int(messages or 0)}


def _agent_lines(db: Session) -> list[str]:
    rows = db.execute(select(AgentRun.agent, AgentRun.status, func.count(), func.coalesce(func.sum(AgentRun.latency_ms), 0))
                      .group_by(AgentRun.agent, AgentRun.status)).all()
    counts = [({"agent": a, "status": s}, float(n)) for a, s, n, _ in rows]
    per_agent: dict[str, list[float]] = {}
    for agent, _status, n, ms in rows:
        acc = per_agent.setdefault(agent, [0.0, 0.0])
        acc[0], acc[1] = acc[0] + float(ms or 0) / MS_PER_SECOND, acc[1] + float(n)
    return (_gauge("pdesk_agent_runs_total", "counter", "Agent runs recorded, by agent and status.", counts)
            + _gauge("pdesk_agent_run_duration_seconds_sum", "counter", "Total recorded agent run time.",
                     [({"agent": a}, v[0]) for a, v in sorted(per_agent.items())])
            + _gauge("pdesk_agent_run_duration_seconds_count", "counter", "Agent runs with a recorded duration.",
                     [({"agent": a}, v[1]) for a, v in sorted(per_agent.items())]))


def _llm_lines(db: Session) -> list[str]:
    rows = db.execute(select(LlmCall.model, LlmCall.response_ok, func.count(), func.coalesce(func.sum(LlmCall.cost_usd), 0.0))
                      .group_by(LlmCall.model, LlmCall.response_ok)).all()
    calls = [({"model": m, "ok": "true" if ok else "false"}, float(n)) for m, ok, n, _ in rows]
    cost: dict[str, float] = {}
    for model, _ok, _n, usd in rows:
        cost[model] = cost.get(model, 0.0) + float(usd)
    return (_gauge("pdesk_llm_calls_total", "counter", "LLM calls recorded in llm_calls, by model and outcome.", calls)
            + _gauge("pdesk_llm_cost_usd_total", "counter", "LLM spend recorded in llm_calls (USD).",
                     [({"model": m}, v) for m, v in sorted(cost.items())]))


def collect_db_series(db: Session) -> str:
    depth = outbox_depth(db)
    lines = _agent_lines(db) + _llm_lines(db) + _gauge("pdesk_outbox_depth", "gauge", "Outbox rows not yet delivered.",
                                                       [({"table": t}, float(n)) for t, n in depth.items()])
    return "\n".join(lines) + "\n"


def render_all(db: Session) -> str:
    """In-process series, then database series; a database failure is reported as a metric, not an error page."""
    try:
        db_part, ok = collect_db_series(db), 1
    except Exception:                                   # scrape must not 500: report the failure as a series and log it
        log.exception("metrics: database series failed")
        db.rollback()
        db_part, ok = "", 0
    health = "# HELP pdesk_metrics_db_scrape_ok 1 when database series were collected.\n" \
             f"# TYPE pdesk_metrics_db_scrape_ok gauge\npdesk_metrics_db_scrape_ok {ok}\n"
    return REGISTRY.render() + db_part + health
