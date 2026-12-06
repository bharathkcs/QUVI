"""A3-01 gap-pricing ladder for one scope line: vendor adder -> peer median -> verified allowance -> unpriced."""
from __future__ import annotations
from typing import Any

from app.agents.a3_bid_leveling.extract import Evidence, VendorBid
from app.agents.base import SourceBook
from app.rules.leveling_rules import adder_for
from app.trust.citations import computation_source, source_for_line


def _peer_median_line(desc: str, tr: str, val: Any, peers: dict[str, Any], book: SourceBook) -> dict[str, Any]:
    sid = book.add(
        computation_source(
            f"median of {len(peers)} peer prices for '{desc}'" + (" (not mentioned by vendor)" if tr == "not_mentioned" else ""),
            [{"vendor": n, "amount": p} for n, p in sorted(peers.items())],
        )
    )
    return {
        "scope": desc,
        "amount": val,
        "basis": "peer_median",
        "gap_source": "peer_median",
        "source_ids": [sid],
        "low": 0.0,
        "high": max(peers.values()),
    }


def _allowance_line(desc: str, c: Any, a: dict[str, Any], book: SourceBook) -> dict[str, Any]:
    sid = book.add(
        computation_source(
            f"verified allowance for '{desc}' dated {a.get('as_of')} ({a.get('source') or 'config'})",
            [{"config": "allowances.yaml", "scope": c, "amount": a["amount"], "as_of": a.get("as_of")}],
        )
    )
    return {
        "scope": desc,
        "amount": float(a["amount"]),
        "basis": "allowance",
        "gap_source": "allowance",
        "source_ids": [sid],
        "low": float(a.get("low", 0.0)),
        "high": float(a.get("high", a["amount"])),
    }


def _unpriced_line(desc: str, peers: dict[str, Any], ev_sid: Any) -> dict[str, Any]:
    return {
        "scope": desc,
        "amount": None,
        "basis": "unpriced",
        "gap_source": "unpriced",
        "source_ids": [ev_sid] if ev_sid else [],
        "high": max(peers.values()) if peers else None,
    }


def _ladder_clarification(vb: VendorBid, tr: str, desc: Any, out: dict[str, Any], clar: list[str]) -> None:
    if tr == "not_mentioned":
        clar.append(f"{vb.name}: please confirm whether '{desc}' is included in your price (not mentioned in your offer).")
    elif out["amount"] is None:
        clar.append(f"{vb.name}: please state the price for '{desc}', which your offer excludes.")


def gap_ladder(
    vb: VendorBid,
    c: Any,
    tr: Any,
    amt: Any,
    ev: Evidence | None,
    peers_inr: Any,
    rate: Any,
    allow: Any,
    desc: Any,
    book: SourceBook,
    clar: list[str],
) -> dict[str, Any] | None:
    """Gap-pricing ladder for one scope line (A3-01): vendor adder -> peer median -> verified allowance -> unpriced."""
    if tr not in ("priced_separately", "excluded", "not_mentioned"):
        return None
    peers = {n: p for n, p in peers_inr.items() if p is not None}
    ev_sid = book.add(source_for_line("", vb.doc, ev.line, value=amt)) if ev else None
    if amt is not None:
        return {"scope": desc, "amount": amt * rate, "basis": "vendor_stated", "gap_source": "vendor", "source_ids": [ev_sid]}
    val, basis = adder_for(None, list(peers.values()))
    if basis == "peer_median":
        out = _peer_median_line(desc, tr, val, peers, book)
    elif (a := allow.get(c)) and a.get("verified") and a.get("amount") is not None:
        out = _allowance_line(desc, c, a, book)
    else:
        out = _unpriced_line(desc, peers, ev_sid)
    _ladder_clarification(vb, tr, desc, out, clar)
    out["treatment"] = tr
    return out
