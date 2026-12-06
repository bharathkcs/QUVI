"""A7-05 / A7-06: disruption days per Monte Carlo draw.

- Plant events (A6 `plant_city` events mapped to the vendor's plant) delay fabrication and apply whatever the ship
  mode or quote basis.
- Route events: a route is ONE choice. When the item's lane has an alternative (e.g. Suez vs Cape), each draw takes
  either the primary legs (their delays) or the alternative legs (extra base days + their delays), whichever is
  shorter for that draw: a mixture, never a sum. Only `route_divert_probability` (config/risk.yaml) of the draws with
  a disrupted primary divert; the "reroute" recovery action forces the alternative. Without a lane, events in the same `exclusive_route_groups`
  (config/risk.yaml) are alternatives too: the larger delay counts, not both.
"""
from __future__ import annotations
from typing import Any

import numpy as np

from app.config import load_yaml


def _hit(U: dict[str, Any], j: int, e: dict[str, Any], cfg: dict[str, Any]) -> np.ndarray:
    p = cfg["event_probability"].get(e.get("status"), 0.0)
    return np.where(U["ev"][:, j] < p, e["delay_low"] + U["ev_d"][:, j] * (e["delay_high"] - e["delay_low"]), 0.0)


def lane_for(code: str | None) -> dict[str, Any] | None:
    if not code:
        return None
    return next((ln for ln in load_yaml("lanes.yaml")["lanes"] if ln["code"] == code), None)


def disruption_days(inp: Any, U: dict[str, Any], cfg: dict[str, Any], over: dict[str, Any], mode: str) -> np.ndarray:
    n = len(U["fab"])
    out = np.zeros(n)
    avoid = set(over.get("avoid_locations", []))
    route: list[tuple[dict[str, Any], np.ndarray]] = []
    for j, e in enumerate(inp.events[: U["ev"].shape[1]]):
        if e.get("kind") == "plant":
            out += _hit(U, j, e, cfg)                               # factory events: every mode, every basis
        elif mode != "air" and e.get("location") not in avoid:
            route.append((e, _hit(U, j, e, cfg)))
    if not route:
        return out
    lane = lane_for(inp.lane_code)
    alt = (lane or {}).get("alternative")
    if lane and alt and not avoid:
        prim, alt_legs = set(lane["legs"]), set(alt["legs"])
        shared, prim_only, alt_only = prim & alt_legs, prim - alt_legs, alt_legs - prim
        d_shared = sum((d for e, d in route if e.get("location") in shared), np.zeros(n))
        d_prim = sum((d for e, d in route if e.get("location") in prim_only), np.zeros(n))
        d_alt = float(alt["base_transit_days"] - lane["base_transit_days"]) \
            + sum((d for e, d in route if e.get("location") in alt_only), np.zeros(n))
        other = sum((d for e, d in route if e.get("location") not in prim | alt_legs and e.get("kind") != "route_alternative"),
                    np.zeros(n))
        # mixture: once the primary chokepoint is disrupted, a share of carriers (config) diverts, and only when the
        # alternative is shorter for that draw; everyone else stays and takes the primary delay
        divert = (U["route"] < float(cfg.get("route_divert_probability", 0.5))) & (d_alt < d_prim)
        return out + d_shared + other + np.where(divert, d_alt, d_prim)
    groups = [set(g) for g in cfg.get("exclusive_route_groups", [])]
    grouped: dict[int, np.ndarray] = {}
    for e, d in route:
        if e.get("kind") == "route_alternative" and not avoid:
            continue                                                # not on this item's route
        gi = next((i for i, g in enumerate(groups) if e.get("location") in g), None)
        if gi is None:
            out = out + d
        else:
            grouped[gi] = np.maximum(grouped.get(gi, np.zeros(n)), d)
    return out + sum(grouped.values(), np.zeros(n))
