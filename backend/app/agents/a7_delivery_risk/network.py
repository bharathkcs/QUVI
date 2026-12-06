"""A7-03 / A7-04: project network. CPM forward/backward pass, joint Monte Carlo with shared draws, counterfactual
"delay caused" per item, and recovery options re-simulated through the network. numpy only.

Model: each package has an arrival on site (`procure_days` from day 0) and an installation duration. Its work starts at
ES = max(arrival, max over predecessors (EF_pred + lag)) and finishes at EF = ES + install_days (finish-to-start links,
the `schedule_links` table). Total float = LS - ES; for a delivery it is also the slack on its arrival date.

P80 is nearest-rank (numpy `inverted_cdf`): the ceil(0.8 n)-th smallest value, so a hand calculation matches exactly.
Delay caused by item i = P80(project finish, all items as sampled) - P80(finish with item i on time), where "on time"
caps its arrival at the planned arrival. The hand-worked case is tests/fixtures/schedule/README.md.
"""
from __future__ import annotations
from typing import Any

import math
from dataclasses import dataclass, replace
from datetime import date, timedelta

import numpy as np

from app.config import load_yaml


@dataclass(frozen=True)
class Node:
    code: str
    procure_days: float                  # planned arrival on site, days after the project start
    install_days: float = 0.0


@dataclass(frozen=True)
class Link:
    pred: str
    succ: str
    lag_days: float = 0.0


def p80(x: Any) -> float:
    return float(np.percentile(np.asarray(x, float), 80, method="inverted_cdf"))


def day_to_date(start: Any, days: float) -> str:
    s = date.fromisoformat(start) if isinstance(start, str) else start
    return (s + timedelta(days=int(math.ceil(float(days))))).isoformat()


def _order(nodes: list[Node], links: list[Link]) -> list[str]:
    """Topological order (Kahn); unknown codes and cycles are errors, never silently dropped."""
    codes = [n.code for n in nodes]
    known = set(codes)
    for lk in links:
        if lk.pred not in known or lk.succ not in known:
            raise ValueError(f"link {lk.pred}->{lk.succ} names an unknown package")
    indeg = {c: 0 for c in codes}
    for lk in links:
        indeg[lk.succ] += 1
    ready = [c for c in codes if indeg[c] == 0]
    out = []
    while ready:
        c = ready.pop(0)
        out.append(c)
        for lk in links:
            if lk.pred == c:
                indeg[lk.succ] -= 1
                if indeg[lk.succ] == 0:
                    ready.append(lk.succ)
    if len(out) != len(codes):
        raise ValueError("schedule links contain a cycle: " + ", ".join(sorted(set(codes) - set(out))))
    return out


def _forward(nodes: list[Node], links: list[Link], arrivals: dict[str, Any], order: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    by = {n.code: n for n in nodes}
    es: dict[str, Any] = {}
    ef: dict[str, Any] = {}
    for c in order:
        start = arrivals[c]
        for lk in links:
            if lk.succ == c:
                start = np.maximum(start, ef[lk.pred] + lk.lag_days)
        es[c], ef[c] = start, start + by[c].install_days
    return es, ef


def cpm(nodes: list[Node], links: list[Link]) -> dict[str, Any]:
    order = _order(nodes, links)
    by = {n.code: n for n in nodes}
    es, ef = _forward(nodes, links, {n.code: float(n.procure_days) for n in nodes}, order)
    finish = max(ef.values())
    lf: dict[str, Any] = {}
    ls: dict[str, Any] = {}
    for c in reversed(order):
        succ = [ls[lk.succ] - lk.lag_days for lk in links if lk.pred == c]
        lf[c] = min(succ) if succ else finish
        ls[c] = lf[c] - by[c].install_days
    out = {c: {"early_start": es[c], "early_finish": ef[c], "late_start": ls[c], "late_finish": lf[c],
               "total_float": ls[c] - es[c], "planned_arrival": by[c].procure_days} for c in order}
    crit = [c for c in order if abs(out[c]["total_float"]) < 1e-9]
    return {"finish": finish, "nodes": out, "critical_path": crit, "order": order}


def finish_samples(nodes: list[Node], links: list[Link], samples: dict[str, np.ndarray]) -> np.ndarray:
    order = _order(nodes, links)
    _, ef = _forward(nodes, links, {c: np.asarray(samples[c], float) for c in order}, order)
    return np.max(np.vstack([ef[c] for c in order]), axis=0)


def delay_caused(nodes: list[Node], links: list[Link], samples: dict[str, np.ndarray]) -> list[dict[str, Any]]:
    base = p80(finish_samples(nodes, links, samples))
    out = []
    for n in nodes:
        s = np.asarray(samples[n.code], float)
        on_time = {**samples, n.code: np.minimum(s, n.procure_days)}
        d = base - p80(finish_samples(nodes, links, on_time))
        out.append({"item": n.code, "delay_caused_days": round(d, 1) if d % 1 else int(d),
                    "p_late": round(float(np.mean(s > n.procure_days)), 3)})
    out.sort(key=lambda r: (-float(r["delay_caused_days"]), r["item"]))
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def recovery_effect(nodes: list[Node], links: list[Link], samples: dict[str, Any], item: str, new_item_samples: Any, action: str,
                    cost: float | None = None) -> dict[str, Any]:
    """A7-04: re-run the network with one item's draws replaced by the recovered ones (same draws elsewhere)."""
    before = p80(finish_samples(nodes, links, samples))
    after = p80(finish_samples(nodes, links, {**samples, item: np.asarray(new_item_samples, float)}))
    saved = before - after
    saved = int(saved) if float(saved).is_integer() else round(saved, 1)
    return {"item": item, "action": action, "finish_p80_before": before, "finish_p80_after": after,
            "project_days_saved_p80": saved, "cost": cost,
            "cost_per_day_saved": round(cost / saved, 2) if cost is not None and saved > 0 else None}


# ------------------------------------------------------------------ joint Monte Carlo
def _phi(z: np.ndarray) -> np.ndarray:
    erf = np.vectorize(math.erf, otypes=[float])
    return np.asarray(0.5 * (1.0 + erf(z / math.sqrt(2.0))))


def joint_uniforms(codes: list[str], lanes: dict[str, str | None], event_ids: dict[str, list[str]], n: int, seed: int) -> dict[str, Any]:
    """Per-item uniforms in the A7 agent layout, drawn jointly: one stream per factor (and per lane / event), so
    items on the same lane share the transit draw, items exposed to the same event share its draw, and fabrication
    draws share one market factor with correlation `joint.fabrication_correlation`."""
    from app.agents.a7_delivery_risk.agent import DeliveryRiskAgent
    rho = float(load_yaml("risk.yaml")["joint"]["fabrication_correlation"])
    ss = np.random.SeedSequence(seed)
    market_ss, lane_ss, event_ss, item_ss = ss.spawn(4)
    z_market = np.random.default_rng(market_ss).standard_normal(n)
    lane_keys = sorted({v for v in lanes.values() if v})
    lane_draw = {k: (g.random(n), g.standard_normal(n))
                 for k, g in zip(lane_keys, (np.random.default_rng(c) for c in lane_ss.spawn(max(len(lane_keys), 1))), strict=False)}
    ev_keys = sorted({e for ids in event_ids.values() for e in ids})
    ev_draw = {k: (g.random(n), g.random(n))
               for k, g in zip(ev_keys, (np.random.default_rng(c) for c in event_ss.spawn(max(len(ev_keys), 1))), strict=False)}
    out = {}
    for code, cs in zip(codes, item_ss.spawn(len(codes)), strict=True):
        sub = int(np.random.default_rng(cs).integers(0, 2**32 - 1))
        ids = event_ids.get(code, [])
        U = DeliveryRiskAgent()._uniforms(n, sub, len(ids))
        z_own = np.random.default_rng(cs).standard_normal(n)
        U["fab"] = _phi(math.sqrt(rho) * z_market + math.sqrt(1 - rho) * z_own)
        lane = lanes.get(code)
        if lane:
            U["ship"], U["ship_z"] = lane_draw[lane]
        for j, e in enumerate(ids):
            U["ev"][:, j], U["ev_d"][:, j] = ev_draw[e]
        out[code] = U
    return out


def _arrival_days(inp: Any, U: dict[str, Any], start: date, over: dict[str, Any] | None = None) -> np.ndarray:
    from app.agents.a7_delivery_risk.agent import DeliveryRiskAgent
    sim = DeliveryRiskAgent().simulate(inp, n=len(U["fab"]), U=U, over=over, seed=0)
    return np.asarray((sim["start"] - start).days + sim["total_days"])


def joint_samples(inputs: dict[str, Any], n: int, seed: int, start: date) -> dict[str, np.ndarray]:
    """Arrival day (after `start`) per item, from one joint draw (see joint_uniforms)."""
    U = _joint_for(inputs, n, seed)
    return {c: _arrival_days(inp, U[c], start) for c, inp in inputs.items()}


def _joint_for(inputs: dict[str, Any], n: int, seed: int) -> dict[str, Any]:
    codes = list(inputs)
    return joint_uniforms(codes, {c: inputs[c].lane_code for c in codes},
                          {c: [str(e.get("id")) for e in inputs[c].events] for c in codes}, n, seed)


def recovery_options(nodes: list[Node], links: list[Link], inputs: dict[str, Any], options: list[dict[str, Any]], n: int = 2000, seed: int = 42,
                     start: date | None = None) -> list[dict[str, Any]]:
    """Callable by other agents (e.g. A8): each option {"item", "action", "over": A7 what-if overrides, "cost"} is
    re-simulated for its item with the same draws, then pushed through the network. Sorted by days saved."""
    start = start or min((i.today or date.today()) for i in inputs.values())
    U = _joint_for(inputs, n, seed)
    base = {c: _arrival_days(inp, U[c], start) for c, inp in inputs.items()}
    out = []
    for o in options:
        new = _arrival_days(inputs[o["item"]], U[o["item"]], start, over=o.get("over"))
        out.append(recovery_effect(nodes, links, base, o["item"], new, o["action"], o.get("cost")))
    out.sort(key=lambda r: (-r["project_days_saved_p80"], r["item"], r["action"]))
    return out


def project_network(nodes: list[Node], links: list[Link], samples: dict[str, np.ndarray], start: Any) -> dict[str, Any]:
    c = cpm(nodes, links)
    fin = finish_samples(nodes, links, samples)
    return {"cpm": {"finish_days": c["finish"], "finish_date": day_to_date(start, c["finish"]), "critical_path": c["critical_path"],
                    "nodes": [{"code": k, **{f: float(v) for f, v in row.items()},
                               "latest_arrival_date": day_to_date(start, row["late_start"])} for k, row in c["nodes"].items()]},
            "mc": {"n": int(len(fin)), "finish_p50_days": float(np.percentile(fin, 50, method="inverted_cdf")),
                   "finish_p80_days": p80(fin), "finish_p80_date": day_to_date(start, p80(fin)),
                   "p_finish_after_plan": round(float(np.mean(fin > c["finish"])), 3)},
            "ranking": delay_caused(nodes, links, samples),
            "method": {"p80": "nearest-rank (numpy inverted_cdf)",
                       "delay_caused": "P80 finish as sampled minus P80 finish with the item's arrival capped at its plan",
                       "links": "finish-to-start with lag; installation starts at max(arrival, predecessors' finish + lag)"}}


def with_plan(nodes: list[Node], plan: dict[str, float]) -> list[Node]:
    return [replace(n, procure_days=float(plan.get(n.code, n.procure_days))) for n in nodes]
