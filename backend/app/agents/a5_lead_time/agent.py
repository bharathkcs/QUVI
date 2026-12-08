"""A5 Lead Time (spec section 9, A5). Method: ml -> benchmark_prior -> quote_only.
Never a single date: always P10/P50/P90 with the method shown (TT-15)."""
from __future__ import annotations
from typing import Any

import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.agents.base import BaseAgent, Envelope, RunMeta, SourceBook, band
from app.config import REPO_ROOT, load_yaml
from app.agents.a5_lead_time.history import category_log_means, seasonal_shifts, vendor_slip_shift, widen_for_shift
from app.agents.a5_lead_time.quote_parser import BASES, parse_quote
from app.ml.lead_time_conformal import dev_feature_medians
from app.ml.train import LT_CAT, LT_NUM, load_model

# features whose value is a property of the order (not the quote itself) and can be explained in plain words
_EXPLAINABLE = ["vendor_on_time_rate", "market_tightness_index", "tariff_exposure", "expedite_requested", "customization",
                "manufacturer_region", "category", "rating_class", "order_quarter", "quantity"]

_FEATURE_TEXT = {
    "vendor_on_time_rate": "Vendor's past on-time delivery rate",
    "market_tightness_index": "Market tightness for this category",
    "manufacturer_region": "Manufacturer region",
    "customization": "Degree of customisation",
    "category": "Equipment category",
    "rating_class": "Rating class",
    "tariff_exposure": "Tariff exposure",
    "expedite_requested": "Expedite requested",
    "order_quarter": "Order quarter",
    "quantity": "Quantity",
    "vendor_quoted_weeks": "Vendor's quoted weeks",
}


def benchmarks() -> pd.DataFrame:
    return pd.read_csv(REPO_ROOT / "datasets/lead_time/public_benchmarks.csv")


def benchmark_for(category: str, rating: str | None) -> dict[str, Any] | None:
    b = benchmarks()
    b = b[(b.category.str.lower() == category.lower()) & b.low_weeks.notna() & b.high_weeks.notna()]
    if rating is not None and (b.rating.str.lower() == rating.lower()).any():
        b = b[b.rating.str.lower() == rating.lower()]
    return None if b.empty else b.iloc[0].to_dict()


MIN_TAIL_SPREAD = 0.10        # P10/P90 sit at least 10% either side of P50, so P90 can never collapse onto P50


def benchmark_weeks(quote_weeks: float, optimism: float, bm: dict[str, Any]) -> dict[str, Any]:
    """P10 < P50 < P90 strictly, even when the quote-based median is above the benchmark's high end."""
    p50 = max(quote_weeks * optimism, bm["low_weeks"])
    return {"p10": min(bm["low_weeks"], p50 * (1 - MIN_TAIL_SPREAD)), "p50": p50,
            "p90": max(bm["high_weeks"], p50 * (1 + MIN_TAIL_SPREAD))}


METHOD_TEXT = {"ml": "Model trained on older orders; it beat the vendor quote on the newest orders (time-ordered test).",
               "benchmark_prior": "Quote adjusted with the published market range for this category.",
               "quote_only": "Only the vendor quote is available: rough range."}


def time_ordered_card(card: dict[str, Any] | None) -> dict[str, Any] | None:
    """The card holding the time-ordered evaluation (A5-04): the current one if it has it, else the registered 3.x
    version (kept even while it is not the current model)."""
    if card and card.get("baseline_shift"):
        return card
    try:
        from app.ml import registry
        from app.ml.lead_time_conformal import VERSION
        return registry.version_card("lead_time", VERSION)
    except (OSError, ValueError):
        return None


def quarter(d: date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


@dataclass
class _Estimate:
    """The range being built: filled by one method path, then adjusted (vendor shift, seasonal rules)."""
    weeks: dict[str, Any] = field(default_factory=dict)  # set on every path before it is read
    drivers: list[dict[str, Any]] = field(default_factory=list)
    method: str | None = None
    note: str | None = None
    abstained: bool = False


def _quote_info(parsed: Any, basis: str | None) -> dict[str, Any]:
    return {"quote_basis": basis, "parsed_from": parsed.parsed_from if parsed else None,
            "ambiguous": bool(parsed and parsed.ambiguous),
            "quote_range_weeks": list(parsed.weeks_range) if parsed and parsed.weeks_range else None,
            "quote_date_range": [d.isoformat() for d in parsed.date_range] if parsed and parsed.date_range else None,
            "quote_anchor": parsed.anchor if parsed else None, "quote_parse_notes": list(parsed.reasons) if parsed else []}


def _estimate_ood(est: _Estimate, basis: str | None, quote_weeks: float, known_cat: bool, aux: dict[str, Any] | None,
                  category: str) -> None:
    """A quote basis the model was not built on: show the quote with the category's usual spread."""
    est.abstained = True
    est.note = f"Quote basis '{basis}' is not one the model was built on: showing the quote with the category's usual spread."
    if not (known_cat and aux and aux.get("quote_band")):
        return
    lo, hi = aux["quote_band"]["by_category"].get(category, aux["quote_band"]["pooled"])
    est.weeks = {"p10": quote_weeks * min(np.exp(lo), 1 - MIN_TAIL_SPREAD), "p50": quote_weeks,
                 "p90": quote_weeks * max(np.exp(hi), 1 + MIN_TAIL_SPREAD)}
    est.method = "abstain_band"


def _ml_note(card: dict[str, Any], aux: dict[str, Any] | None) -> str | None:
    if card.get("split") == "time_ordered":
        return None
    held = (aux or {}).get("not_promoted_reason")
    return (f"Model lead_time@{card['version']} (random split; beats the vendor quote on MAE on its test split)."
            + (f" The time-ordered model {(aux or {})['version']} is registered but not used: {held}" if held else ""))


def _baseline_applies(card: dict[str, Any] | None, aux: dict[str, Any] | None, category: str, cmeans: dict[str, float]) -> bool:
    return bool(card and not card.get("passed_gate") and (aux or {}).get("baseline_shift", {}).get("passed_coverage")
                and category in cmeans)


def _estimate_baseline(est: _Estimate, aux: dict[str, Any] | None, vshift: dict[str, Any], quote_weeks: float) -> None:
    bs = (aux or {})["baseline_shift"]
    ls = vshift["log_shift"]
    est.weeks = {"p10": quote_weeks * np.exp(ls + bs["lo"]), "p50": quote_weeks * np.exp(ls),
                 "p90": quote_weeks * np.exp(ls + bs["hi"])}
    est.method = "baseline_shift"
    est.note = ("The model did not beat the vendor quote on the newest orders (time-ordered test), so this uses the "
                "quote plus the category and vendor shift.")


SHIFTED_METHODS = ("ml", "quote_only")           # the vendor's own record moves these; baseline_shift already carries it


def _apply_vendor_shift(est: _Estimate, vshift: dict[str, Any]) -> None:
    if est.method in SHIFTED_METHODS and vshift["delta_vs_category"]:
        f = float(np.exp(vshift["delta_vs_category"]))
        est.weeks = {k: v * f for k, v in est.weeks.items()}
    if est.method in (*SHIFTED_METHODS, "baseline_shift") and vshift["weight"]:
        est.weeks = widen_for_shift(est.weeks, vshift["shift_se"])


def _apply_fallback(est: _Estimate, bm: dict[str, Any] | None, ood_basis: bool, quote_weeks: float, cfg: dict[str, Any],
                    known_cat: bool, category: str) -> None:
    """benchmark_prior, else quote_only, when no model path produced a range."""
    if est.method is None and bm is not None and not ood_basis:
        est.method = "benchmark_prior"
        est.weeks = benchmark_weeks(quote_weeks, cfg["quote_optimism"], bm)
    if est.method is not None:
        return
    est.method = "quote_only"
    qo = cfg["quote_only"]
    est.weeks = {k: quote_weeks * qo[k] for k in ("p10", "p50", "p90")}
    if not known_cat or ood_basis:
        est.abstained = True
        est.note = est.note or f"'{category}' is a category the model has not seen: rough range around the quote."


def _market_driver(bm: dict[str, Any], rating_class: str | None, category: str, book: SourceBook) -> dict[str, Any]:
    sid = book.add({"type": "benchmark", "description": f"{bm['benchmark_id']}: {bm['category']} {bm['rating']} "
                    f"{bm['low_weeks']:g}-{bm['high_weeks']:g} weeks ({bm['period']}, {bm['source_org']})", "url": bm["source_url"]})
    return {"feature": "market", "text": f"Market for {rating_class or ''} {category} reported at "
            f"{bm['low_weeks']:g}-{bm['high_weeks']:g} weeks ({bm['period']})", "source_ids": [sid]}


def _apply_seasonal(est: _Estimate, seasonal: list[dict[str, Any]], book: SourceBook) -> None:
    for s in seasonal:
        sid = book.add({"type": "rule", "description": f"Seasonal rule {s['id']}: {s['label']}", "source": s["source"]})
        if s["applies_to"] == "fabrication":
            # a closure can only delay, and the vendor may already have allowed for it: P50 and P90 move, P10 stays
            est.weeks = {k: v + (s["shift_days"] / 7 if k != "p10" else 0.0) for k, v in est.weeks.items()}
        est.drivers.append({"feature": "seasonal", "delta_weeks": round(s["shift_days"] / 7, 1) if s["applies_to"] == "fabrication" else 0.0,
                            "text": f"{s['label']}: +{s['shift_days']:g} days ({s['applies_to']}"
                                    + ("; P50 and P90 moved, early end unchanged" if s["applies_to"] == "fabrication"
                                       else "; passed to Delivery Risk")
                                    + f") - source: {s['source']}",
                            "source": s["source"], "source_ids": [sid]})


def _read_quote(quote_text: str | None, quote_basis: str | None, order_date: date,
                quote_weeks: float | None) -> tuple[Any, str | None, dict[str, Any], float | None]:
    """(parsed quote, basis, quote info, weeks): the caller's weeks win over the parsed ones."""
    parsed = parse_quote(quote_text, ref_date=order_date) if quote_text else None
    basis = quote_basis or (parsed.basis if parsed else None)
    if quote_weeks is None and parsed is not None and parsed.weeks:
        quote_weeks = parsed.weeks
    return parsed, basis, _quote_info(parsed, basis), quote_weeks


def _range_warning(parsed: Any) -> list[str]:
    if parsed is None or not parsed.weeks_range:
        return []
    return [f"Vendor quoted a range ({parsed.weeks_range[0]:g}-{parsed.weeks_range[1]:g} weeks); the upper value is used."]


def _vendor_shift(aux: dict[str, Any] | None, cmeans: dict[str, float], vendor_history: list[dict[str, Any]] | None,
                  category: str, vendor: str | None) -> dict[str, Any]:
    pooled = (aux or {}).get("baseline_shift", {}).get("pooled_log_mean", float(np.mean(list(cmeans.values()))) if cmeans else 0.0)
    return vendor_slip_shift(vendor_history, cmeans.get(category, pooled), vendor)


def _missing_inputs(otr: Any) -> list[dict[str, Any]]:
    if otr is not None:
        return []
    return [{"field": "vendor_on_time_rate", "reason": "not provided; no on-time record for this vendor"}]


def _resolve_release(release_date: date | None, release_basis: str, today: date, est_resubmittal_days: int) -> tuple[date, str]:
    if release_date is not None:
        return release_date, release_basis
    basis = "projected (resubmittal pending)" if est_resubmittal_days else "projected (today)"
    return today + timedelta(days=est_resubmittal_days), basis


def _confidence(est: _Estimate, n_comp: int) -> float:
    if est.abstained:
        return 0.4
    if est.method == "ml" and est.weeks["p90"] / est.weeks["p50"] <= 1.35 and n_comp >= 30:
        return 0.85
    if est.method in ("ml", "benchmark_prior", "baseline_shift"):
        return 0.7
    return 0.5


class LeadTimeAgent(BaseAgent):
    code, name, version = "A5", "lead_time", "1.1.0"

    def run(self, item_code: str, category: str, *args: Any, **kwargs: Any) -> Envelope:
        """The estimate below, plus the public-quote range for the item's family (TRACK03 Step 9; see public_quotes.py)."""
        from app.agents.a5_lead_time.public_quotes import with_public_quotes
        return with_public_quotes(self._estimate(item_code, category, *args, **kwargs), category)

    def _estimate(self, item_code: str, category: str, rating_class: str | None = None, vendor_quote_weeks: float | None = None,
            manufacturer_region: str | None = None, order_date: date | None = None, release_date: date | None = None,
            release_basis: str = "actual", features: dict[str, Any] | None = None, today: date | None = None,
            est_resubmittal_days: int = 0, quote_text: str | None = None, quote_basis: str | None = None,
            vendor: str | None = None, vendor_history: list[dict[str, Any]] | None = None) -> Envelope:
        t0 = time.perf_counter()
        cfg = load_yaml("risk.yaml")
        book = SourceBook()
        warnings: list[str] = []
        today = today or date.today()
        order_date = order_date or today
        parsed, basis, qinfo, vendor_quote_weeks = _read_quote(quote_text, quote_basis, order_date, vendor_quote_weeks)
        if vendor_quote_weeks is None:
            return self._no_quote(item_code, qinfo, parsed, warnings, book, t0, release_date, release_basis)
        warnings += _range_warning(parsed)

        model, card = load_model("lead_time")
        aux = time_ordered_card(card)                 # baseline shift + conformal bands from the time-ordered evaluation
        cmeans = category_log_means(aux)
        vshift = _vendor_shift(aux, cmeans, vendor_history, category, vendor)
        otr = (features or {}).get("vendor_on_time_rate")
        missing = _missing_inputs(otr)
        n_comp = int(((card or {}).get("category_counts", {})).get(category, 0))
        known_cat, ood_basis = n_comp > 0, basis is not None and basis not in BASES
        est = _Estimate()
        if ood_basis:
            _estimate_ood(est, basis, vendor_quote_weeks, known_cat, aux, category)
        elif model is not None and n_comp >= 30 and manufacturer_region:
            est.weeks, est.drivers, otr_used = self._ml(model, card, cfg, category, rating_class, manufacturer_region, order_date,
                                                        vendor_quote_weeks, features, warnings, book)
            if otr is None:
                missing[0]["reason"] += f"; the model used the training median ({otr_used:.2f}) in its place"
            est.method, est.note = "ml", _ml_note(card, aux)
        elif _baseline_applies(card, aux, category, cmeans):
            _estimate_baseline(est, aux, vshift, vendor_quote_weeks)
        bm = benchmark_for(category, rating_class)
        _apply_fallback(est, bm, ood_basis, vendor_quote_weeks, cfg, known_cat, category)
        _apply_vendor_shift(est, vshift)
        if vshift["n"] and est.method in (*SHIFTED_METHODS, "baseline_shift"):
            est.drivers.append({"feature": "vendor_slip", "delta_weeks": None, "text": vshift["text"], "source_ids": []})
        if bm is not None:
            est.drivers.append(_market_driver(bm, rating_class, category, book))

        release_date, release_basis = _resolve_release(release_date, release_basis, today, est_resubmittal_days)
        completion = release_date + timedelta(days=round(float(est.weeks["p50"]) * 7))
        seasonal = seasonal_shifts(manufacturer_region, completion=completion)
        _apply_seasonal(est, seasonal, book)
        return self._finish(est, item_code, qinfo, vendor_quote_weeks, release_date, release_basis, vshift, otr, missing, seasonal,
                            n_comp, card, warnings, book, t0)

    def _no_quote(self, item_code: str, qinfo: dict[str, Any], parsed: Any, warnings: list[str], book: SourceBook, t0: float,
                  release_date: date | None, release_basis: str) -> Envelope:
        handoff = ("Ask the vendor to confirm the date: " + "; ".join(parsed.reasons) + "." if parsed and parsed.ambiguous
                   else "Vendor quote is missing; ask the vendor for a quoted lead time.")
        return self._out(item_code, "insufficient_data", {"item_code": item_code, **qinfo}, None, None, [],
                         warnings + ["Vendor quote missing or unreadable."], book, t0, 0.0, handoff, None, release_date, release_basis)

    def _finish(self, est: _Estimate, item_code: str, qinfo: dict[str, Any], quote_weeks: float, release_date: date,
                release_basis: str, vshift: dict[str, Any], otr: Any, missing: list[dict[str, Any]], seasonal: list[dict[str, Any]],
                n_comp: int, card: Any, warnings: list[str], book: SourceBook, t0: float) -> Envelope:
        """Round the range, derive dates / confidence / status and wrap everything in the envelope."""
        method, abstained = est.method, est.abstained
        weeks = {k: round(float(v), 1) for k, v in est.weeks.items()}
        dates = {k: (release_date + timedelta(days=round(w * 7))).isoformat() for k, w in weeks.items()}
        conf = _confidence(est, n_comp)
        conformal = (card or {}).get("conformal") if method == "ml" else None
        result = {"item_code": item_code, "method": method, "model_version": f"lead_time@{card['version']}" if method == "ml" else None,
                  "weeks": weeks, "dates": dates, "vendor_quote_weeks": quote_weeks, "release_date": release_date.isoformat(),
                  "release_date_basis": release_basis, "drivers": est.drivers, "n_comparables": n_comp,
                  "note": "A range, not a promise: plan to P50, protect against P90.", **qinfo,
                  "method_note": est.note or METHOD_TEXT.get(method or ""), "abstained": abstained,
                  "confidence_label": "low confidence" if abstained else None,
                  "coverage_target": conformal["coverage_target"] if conformal else None,
                  "vendor_shift": vshift, "vendor_on_time_rate": otr, "missing_inputs": missing, "seasonal": seasonal,
                  "seasonal_transport_days": sum(s["shift_days"] for s in seasonal if s["applies_to"] == "transport")}
        summ = f"{item_code}: {weeks['p10']:.0f}-{weeks['p90']:.0f} weeks (most likely {weeks['p50']:.0f}) after release, method {method}" \
               + (" (low confidence)." if abstained else ".")
        status = "needs_human" if method == "quote_only" or abstained else "ok"
        handoff = None if status == "ok" else (est.note or "Only the vendor quote is available; rough estimate.")
        return self._out(item_code, status, result, summ, conf, [], warnings, book, t0, conf, handoff, card, release_date, release_basis)


    def _ml(self, model: Any, card: dict[str, Any], cfg: dict[str, Any], category: str, rating_class: str | None, region: str | None,
            order_date: date, quote: float, features: dict[str, Any] | None, warnings: list[str],
            book: SourceBook) -> tuple[dict[str, Any], list[dict[str, Any]], float]:
        """A5 step 4-5: the quantile model's P10/P50/P90 around the quote, with SHAP drivers and the quote-bias driver."""
        d = cfg["lead_time_defaults"]
        medians = card.get("feature_medians") or dev_feature_medians()
        otr = (features or {}).get("vendor_on_time_rate", medians["vendor_on_time_rate"])
        feats = {
            "category": category,
            "rating_class": rating_class or "",
            "manufacturer_region": region,
            "customization": d["customization"],
            "order_quarter": quarter(order_date),
            "quantity": d["quantity"],
            "market_tightness_index": d["market_tightness_index"],
            "tariff_exposure": d["tariff_exposure"],
            "expedite_requested": d["expedite_requested"],
            **(features or {}),
            "vendor_on_time_rate": otr,
            "vendor_quoted_weeks": quote,
        }
        defaulted = [k for k in ("market_tightness_index", "customization") if k not in (features or {})]
        if defaulted:
            warnings.append(f"Default values used for: {', '.join(defaulted)} (set them on the item to sharpen the range).")
        X = pd.DataFrame([feats])[LT_CAT + LT_NUM]
        q = {k: float(v[0]) for k, v in model.predict_quantiles(X).items()}
        qhat = model.qhat
        weeks = {"p10": quote * np.exp(q[0.1] - qhat), "p50": quote * np.exp(q[0.5]), "p90": quote * np.exp(q[0.9] + qhat)}
        drivers = self._drivers(model, X, feats, weeks["p50"], quote, q[0.5])
        sid = book.add({"type": "model", "description": f"lead_time@{card['version']} model card", "metrics": card["metrics"]})
        for dr in drivers:
            dr["source_ids"] = [sid]
        optimism = weeks["p50"] / quote - 1
        drivers.insert(
            0,
            {
                "feature": "quote_bias",
                "delta_weeks": round(float(weeks["p50"] - quote), 1),
                "source_ids": [sid],
                "text": f"Comparable orders arrived {abs(optimism) * 100:.0f}% {'later' if optimism > 0 else 'earlier'} than quoted",
            },
        )
        return weeks, drivers, float(otr)

    @staticmethod
    def _drivers(model: Any, X: pd.DataFrame, feats: dict[str, Any], p50_weeks: float, quote: float, r50: float) -> list[dict[str, Any]]:
        """Spec A5 step 5: SHAP values (LightGBM pred_contrib) on the P50 model; the top 3 become plain sentences with
        their effect in weeks. A model without SHAP values falls back to one-feature-at-a-time attribution."""
        out: list[dict[str, Any]] = []
        contrib = model.contributions(X) if hasattr(model, "contributions") else None
        if contrib:
            c = contrib[0]
            for f in _EXPLAINABLE:
                delta = p50_weeks - quote * np.exp(r50 - c.get(f, 0.0))  # P50 with vs without this feature's contribution
                if abs(delta) >= 0.5:
                    out.append(
                        {
                            "feature": f,
                            "delta_weeks": round(float(delta), 1),
                            "shap_log_ratio": round(c.get(f, 0.0), 4),
                            "method": "shap",
                            "text": f"{_FEATURE_TEXT[f]} ({feats[f]}) {'adds' if delta > 0 else 'removes'} about {abs(delta):.0f} "
                            f"week{'' if round(abs(delta)) == 1 else 's'}",
                        }
                    )
        else:
            base = {
                "vendor_on_time_rate": 0.85,
                "market_tightness_index": 1.0,
                "tariff_exposure": 0,
                "expedite_requested": 0,
                "customization": "standard",
                "manufacturer_region": "India",
            }
            for f, v in base.items():
                if feats.get(f) == v:
                    continue
                X2 = X.copy()
                X2[f] = v
                delta = p50_weeks - quote * np.exp(float(model.predict_quantiles(X2)[0.5][0]))
                if abs(delta) >= 0.5:
                    out.append(
                        {
                            "feature": f,
                            "delta_weeks": round(float(delta), 1),
                            "method": "perturbation",
                            "text": f"{_FEATURE_TEXT[f]} ({feats[f]}) {'adds' if delta > 0 else 'removes'} about {abs(delta):.0f} "
                            f"week{'' if round(abs(delta)) == 1 else 's'}",
                        }
                    )
        out.sort(key=lambda x: -abs(x["delta_weeks"]))
        return out[:3]

    def _out(
        self,
        item_code: str,
        status: str,
        result: Any,
        summary: str | None,
        conf: Any,
        _unused: Any,
        warnings: list[str],
        book: SourceBook,
        t0: float,
        conf2: Any,
        handoff: Any,
        card: dict[str, Any] | None,
        *_: Any,
    ) -> Envelope:
        conf = conf2 if conf is None else conf
        return Envelope(
            agent=self.agent_id,
            agent_version=self.version,
            run_id=self.new_run_id(),
            subject={"type": "item", "id": item_code, "code": item_code},
            status=status,
            summary=summary or f"{item_code}: insufficient data for a lead-time range.",
            result=result or {"item_code": item_code},
            confidence=conf,
            confidence_band=band(conf),
            handoff_reason=handoff,
            sources=book.items,
            warnings=warnings,
            run_meta=RunMeta(
                models=[result["model_version"]] if result and result.get("method") == "ml" else [], latency_ms=int((time.perf_counter() - t0) * 1000)
            ),
        )
