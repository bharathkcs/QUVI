"""A3 per-vendor helpers: scope treatment, base vendor row, FX, RFQ items and the rank-eligibility gate."""
from __future__ import annotations
from typing import Any

import math

from app.agents.a3_bid_leveling.extract import Evidence, VendorBid
from app.parsing.pdf import ParsedDocument
from app.rules.leveling_commercial import parse_rfq_item


def _treatment(evs: list[Evidence]) -> tuple[str, float | None, Evidence | None]:
    """Explicit exclusion beats inclusion beats implicit; amount => priced_separately."""
    excl = [e for e in evs if e.kind == "excl"]
    if excl:
        with_amt = [e for e in excl if e.amount is not None]
        if with_amt:
            return "priced_separately", with_amt[0].amount, with_amt[0]
        return "excluded", None, excl[0]
    incl = [e for e in evs if e.kind == "incl"]
    if incl:
        return "included", None, incl[0]
    return "not_mentioned", None, None


def _base_out(vb: VendorBid, trust_labels: dict[str, str]) -> dict[str, Any]:
    return {"vendor": vb.name, "trust_label": trust_labels.get(vb.name, "UNVERIFIED"), "quoted_total": vb.quoted_total,
            "quoted_currency": vb.total_currency if vb.quoted_total is not None else None, "adders": [], "leveled_total": None,
            "conditions": [], "anomalies": [], "delivery_weeks": vb.delivery_weeks, "validity_days": vb.validity_days,
            "status": "comparable", "block_reasons": [], "tax_basis": vb.tax_basis, "gst_rate": vb.tax_rate, "waterfall": [],
            "alternates": [], "fx": None,
            "review": ["VALIDITY_CONFLICT"] * vb.validity_conflict + ["SEVERAL_DELIVERY_PERIODS"] * vb.delivery_multiple,
            "flags": ["DELIVERY_IMPLAUSIBLE"] if vb.delivery_flagged else [],
            "validity_conflict": vb.validity_conflict, "delivery_multiple": vb.delivery_multiple,   # TRACK03 Step 4
            "unpriced_scope": [],
            "disagreement": bool(vb.disagreements), "disagreements": []}


def _blocked(vb: VendorBid, trust_labels: dict[str, str], reasons: list[str]) -> dict[str, Any]:
    """A vendor that cannot be compared fairly: shown with the reason, never ranked."""
    out = _base_out(vb, trust_labels)
    out.update({"status": "not_comparable", "block_reasons": reasons})
    return out


def _usable_fx(f: dict[str, Any]) -> bool:
    """A rate converts only when it is a finite positive number with an as-of date (BR-20: no dated rate, no conversion)."""
    try:
        raw: Any = f.get("rate")
        rate = float(raw)
    except (TypeError, ValueError):
        return False
    return math.isfinite(rate) and rate > 0 and str(f.get("as_of") or "").strip() not in ("", "None")


def _fx_rate(vb: VendorBid, currency: str, fx: dict[str, dict[str, Any]]) -> tuple[float | None, dict[str, Any] | None, str | None]:
    """(rate to `currency`, fx record, problem). Mixed currencies in one bid, or no dated rate -> problem."""
    curs = set(vb.currencies) | ({vb.total_currency} if vb.quoted_total is not None else set())
    if len(curs) > 1:
        return None, None, f"mixes currencies ({', '.join(sorted(curs))})"
    code = next(iter(curs), currency)
    if code == currency:
        return 1.0, None, None
    f = fx.get(code)
    if f is not None and _usable_fx(f):
        return float(f["rate"]), {"currency": code, "rate": float(f["rate"]), "as_of": f.get("as_of"), "source": f.get("source")}, None
    return None, None, f"priced in {code} and no dated FX rate exists"


def _rfq_items(spec: ParsedDocument | None, boq: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if boq is not None:
        return [dict(b) for b in boq]
    if spec is None:
        return []
    return [it for ln in spec.clean_lines() if (it := parse_rfq_item(ln.text))]


def rank_blockers(v: dict[str, Any], currency: str, confirmed: set[str]) -> list[str]:
    """Why a leveled vendor must not be ranked (empty = rankable). Strict: any unpriced scope, an unconvertible
    currency (no usable dated FX rate) or an assumed currency the buyer has not confirmed blocks ranking."""
    out: list[str] = []
    lt = v.get("leveled_total")
    if lt is None or not isinstance(lt, (int, float)) or not math.isfinite(lt):
        out.append("NO_LEVELED_TOTAL")
    if v.get("unpriced_scope") or any(a.get("amount") is None for a in v.get("adders") or []):
        out.append("UNPRICED_SCOPE")
    cur = v.get("quoted_currency")
    if cur not in (None, currency) and not (v.get("fx") and _usable_fx(v["fx"]) and v["fx"].get("currency") == cur):
        out.append("CURRENCY_MISMATCH")
    if "CURRENCY_ASSUMED" in (v.get("review") or []) and v.get("vendor") not in confirmed:
        out.append("CURRENCY_ASSUMED")
    return out


def enforce_rank_eligibility(vendors_out: list[dict[str, Any]], currency: str, confirmed: set[str], warnings: list[str],
                             clar: list[str]) -> None:
    """Final gate before ranking: a 'comparable' vendor that fails `rank_blockers` is demoted with a clarification."""
    for v in vendors_out:
        if v["status"] != "comparable":
            continue
        reasons = rank_blockers(v, currency, confirmed)
        if not reasons:
            continue
        v.update({"status": "not_comparable", "leveled_total": None,
                  "block_reasons": list(dict.fromkeys(v["block_reasons"] + reasons + ["NOT_COMPARABLE_WITHOUT_CLARIFICATION"]))})
        warnings.append(f"{v['vendor']}: not ranked ({', '.join(reasons)}); clarification needed.")
        clar.append(f"{v['vendor']}: please clarify your offer ({', '.join(r.lower().replace('_', ' ') for r in reasons)}) "
                    "before it can be ranked.")
