"""Bid model, independent truth leveling and bid rendering for the generation-2 blind sets (W10).

Truth policy (documented engineering policy, never derived from agent output):
- Compare on one tax basis: ex-tax (BR-22). "Inclusive of GST 18%" is divided by 1.18; a separate GST line is removed.
- Convert foreign bids at the package's dated rate. A bid in a currency with no supplied rate cannot be compared.
- Leveled total = ex-tax quoted total + adders (BR-20): the vendor's own stated price for an excluded scope line; else the
  median of at least two peers' stated prices for that line; else the line is an unpriced gap and the bid is not comparable.
- Winner = lowest leveled total among comparable bids. Tie band (W2 policy): if the next bid is within 1% of the lowest,
  prefer the lower price unless the other is faster by >= 4 weeks AND delivery matters for the package (on the critical
  path, or float below the delivery gap). Every tie-band package is marked tie=true, readiness READY_WITH_CONDITIONS.
- A revised bid supersedes the vendor's earlier offer. A re-sent identical copy is one bid. Collusion signals are flagged
  for a person; they do not by themselves change the lowest-price winner (BR-11: no automatic accusation).
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field, replace
from pathlib import Path

from blind_v2_render import (
    Table,
    Text,
    european,
    indian,
    render_pdf,
    scan_pdf,
    western,
    write_xlsx,
)

GST = 0.18
TIE_PCT = 1.0
TIE_WEEKS = 4
SCOPE = ("freight", "commissioning", "fat", "spares")
SCOPE_DESC = {"freight": "Freight to site", "commissioning": "Site testing and commissioning",
              "fat": "Factory acceptance test (witnessed by purchaser)", "spares": "Two-year operational spares"}
SCOPE_INCL = {
    "freight": ["Freight up to site: included in the above price.", "Transportation to site is included in our price.",
                "Price is on FOR site basis (freight to site included)."],
    "commissioning": ["Site testing and commissioning: included.", "Commissioning at site is in our scope and included."],
    "fat": ["Factory acceptance test, witnessed by the purchaser: included.", "FAT with purchaser witnessing is included."],
    "spares": ["Spares for 2 years of operation: included.", "Two-year operational spares are included in the offer."],
}
HI = {"total": "कुल मूल्य", "basic": "मूल मूल्य", "gst": "जीएसटी", "grand": "कुल योग", "delivery": "डिलीवरी",
      "validity": "वैधता", "warranty": "वारंटी", "payment": "भुगतान", "freight": "माल भाड़ा", "commissioning": "कमीशनिंग",
      "fat": "फैक्टरी स्वीकृति परीक्षण", "spares": "अतिरिक्त पुर्जे"}
TA = {"total": "மொத்த விலை", "basic": "அடிப்படை விலை", "gst": "ஜிஎஸ்டி", "grand": "மொத்தத் தொகை", "delivery": "விநியோகம்",
      "validity": "செல்லுபடி", "warranty": "உத்தரவாதம்", "payment": "கட்டணம்", "freight": "சரக்கு கட்டணம்",
      "commissioning": "ஆணையிடுதல்", "fat": "தொழிற்சாலை ஏற்பு சோதனை", "spares": "உதிரி பாகங்கள்"}
FX = {"USD": {"rate": 83.25, "as_of": "2026-11-28", "source": "_SYNTHETIC fixed rate (blind set v2)"},
      "EUR": {"rate": 90.40, "as_of": "2026-11-28", "source": "_SYNTHETIC fixed rate (blind set v2)"},
      "GBP": {"rate": 105.60, "as_of": "2026-11-28", "source": "_SYNTHETIC fixed rate (blind set v2)"}}
HIDDEN_RATE = {"SGD": 62.10, "JPY": 0.55}      # plausible rates NOT given to the agent (used only to build the trap)
ITEMS = {
    "MV switchgear": [("Incomer panel 1250 A", 2), ("Outgoing feeder panel 630 A", 6), ("Bus coupler panel", 1),
                      ("Bus riser panel", 1), ("Control and relay panel", 2)],
    "LV switchboard": [("Main incomer ACB 4000 A", 2), ("Outgoing MCCB feeder 400 A", 14), ("Bus coupler ACB", 1),
                       ("APFC panel 600 kVAr", 1)],
    "Distribution transformer": [("Transformer 2500 kVA 11/0.433 kV", 3), ("OLTC with RTCC panel", 3),
                                 ("Neutral grounding resistor", 3)],
    "UPS system": [("UPS module 500 kVA", 4), ("Battery bank VRLA 15 min", 4), ("Static bypass panel", 2),
                   ("Maintenance bypass panel", 2)],
    "Busway": [("Busway 4000 A, per metre", 180), ("Tap-off unit 630 A", 12), ("Flanged end", 6)],
    "Diesel generator": [("DG set 2000 kVA", 3), ("Synchronising panel", 1), ("Day tank 990 L", 3)],
}
VENDORS = ["Kaveri Switchgear Works Pvt Ltd", "Ashcombe Electricals Ltd", "Brindavan Power Systems Pvt Ltd",
           "Tamarind Energy Products", "Halvorsen Grid AB", "Ostrander Power LLC", "Velammal Transformers Pvt Ltd",
           "Neelgiri Electro Controls", "Quillon Power Equipment Ltd", "Rourkela Fabricators Pvt Ltd",
           "Sundarban Electric Co", "Thornbury Systems Ltd", "Udaipur Powertech Pvt Ltd", "Vellore Panel Industries",
           "Wexford Switchgear GmbH", "Yamuna Electricals Pvt Ltd", "Zephyr Grid Solutions", "Pallava Engineering Works",
           "Coromandel Power Devices", "Deccan Electro Systems Pvt Ltd", "Ibex Energy Hardware Ltd",
           "Lakshadweep Controls Pvt Ltd", "Moravia Elektro s.r.o.", "Ennore Cable & Bus Ltd"]
SYN = " (synthetic)"


@dataclass
class Bid:
    name: str
    currency: str = "INR"
    boq: list[tuple[str, int, float]] = field(default_factory=list)
    tax_mode: str = "gst_extra"            # gst_extra | gst_incl | gst_line | net (foreign, excl. VAT/duties)
    scope: dict[str, tuple[str, float | None]] = field(default_factory=dict)   # line -> (incl|priced|unpriced, amount)
    delivery: int = 30
    validity: int = 90
    warranty: int = 24
    advance: int = 20
    style: str = "plain"                   # plain | table | hi | ta | xlsx | rotated
    scan: int | None = None                # None = born digital; 0/90 = image-only scan (rotation)
    revised_from: float | None = None      # ex-tax total of the superseded offer (renders a second, earlier file)
    duplicate: str | None = None           # display-name variant of a re-sent identical copy
    collusion: str | None = None           # shared quirk text for a collusion pair
    numbers: str = "indian"                # indian | western | lakh | european
    ref: str = "Q/2026/001"
    date: str = "2026-11-20"
    contact: str = "+91-44-5550-0000"

    @property
    def ex_tax(self) -> float:
        return float(sum(q * u for _d, q, u in self.boq))

    @property
    def printed_total(self) -> float:
        if self.tax_mode == "gst_incl":
            return float(round(self.ex_tax * (1 + GST)))
        if self.tax_mode == "gst_line":
            return self.ex_tax + round(self.ex_tax * GST)
        return self.ex_tax

    @property
    def truth_ex_tax(self) -> float:
        return self.printed_total / (1 + GST) if self.tax_mode == "gst_incl" else self.ex_tax

    @property
    def slug(self) -> str:
        return self.name.split()[0].lower()


def make_boq(rng: random.Random, category: str, target: float, unit_round: int) -> list[tuple[str, int, float]]:
    items = ITEMS[category]
    shares = [rng.uniform(0.6, 1.4) * q for _d, q in items]
    s = sum(shares)
    return [(d, q, max(unit_round, round(target * sh / s / q / unit_round) * unit_round)) for (d, q), sh in zip(items, shares, strict=False)]


def scale_boq(boq, k: float, unit_round: int):
    return [(d, q, round(u * k / unit_round) * unit_round) for d, q, u in boq]


# ------------------------------------------------------------------ truth
def level(bids: list[Bid], fx: dict) -> dict[str, dict]:
    """Independent leveled totals in INR, ex-tax. Returns name -> row."""
    rates = {b.name: (1.0 if b.currency == "INR" else (fx.get(b.currency) or {}).get("rate")) for b in bids}
    out = {}
    for b in bids:
        rate = rates[b.name]
        row = {"currency": b.currency, "ex_tax_total": round(b.truth_ex_tax, 2), "printed_total": b.printed_total,
               "accepted_totals": sorted({round(b.printed_total, 2), round(b.ex_tax, 2)}), "adders_inr": {},
               "comparable": True, "reason": None, "leveled_inr": None}
        if rate is None:
            row.update(comparable=False, reason=f"no exchange rate supplied for {b.currency}")
            out[b.name] = row
            continue
        total = b.truth_ex_tax * rate
        for line in SCOPE:
            kind, amt = b.scope.get(line, ("incl", None))
            if kind == "priced":
                row["adders_inr"][line] = round(amt * rate, 2)
            elif kind == "unpriced":
                peers = [o.scope[line][1] * rates[o.name] for o in bids if o is not b and rates[o.name]
                         and o.scope.get(line, ("incl", None))[0] == "priced"]
                if len(peers) >= 2:
                    row["adders_inr"][line] = round(statistics.median(peers), 2)
                else:
                    row.update(comparable=False, reason=f"unpriced scope gap: {SCOPE_DESC[line]}")
        total += sum(row["adders_inr"].values())
        if row["comparable"]:
            row["leveled_inr"] = round(total, 2)
        out[b.name] = row
    return out


def decide(bids: list[Bid], rows: dict[str, dict], critical_path: bool, float_weeks: int) -> dict:
    comp = sorted((r["leveled_inr"], n) for n, r in rows.items() if r["comparable"])
    if not comp:
        return {"winner": None, "tie": False, "readiness": "NOT_READY", "band": []}
    low = comp[0][0]
    band = [n for t, n in comp if (t - low) / low * 100 <= TIE_PCT]
    if len(band) == 1:
        return {"winner": comp[0][1], "tie": False, "readiness": None, "band": band}
    by = {b.name: b for b in bids}
    cheap = comp[0][1]
    fastest = min(band[1:], key=lambda n: by[n].delivery)
    gain = by[cheap].delivery - by[fastest].delivery
    matters = critical_path or float_weeks < gain
    win = fastest if gain >= TIE_WEEKS and matters else cheap
    return {"winner": win, "tie": True, "readiness": "READY_WITH_CONDITIONS", "band": band,
            "delivery_gain_weeks": gain, "delivery_matters": matters}


# ------------------------------------------------------------------ rendering
def money(b: Bid, amount: float, allow_lakh: bool = True) -> str:
    c = b.currency
    if c == "INR":
        if b.numbers == "lakh" and allow_lakh and round(amount) % 1000 == 0:
            return f"INR {amount / 1e5:.2f} lakh"
        if b.numbers == "western":
            return f"INR {western(amount)}"
        return f"INR {indian(amount)}"
    if b.numbers == "european":
        return f"{c} {european(amount)}"
    return f"{c} {western(amount, 2)}"


def _label(b: Bid, key: str, english: str) -> str:
    table = HI if b.style == "hi" else TA if b.style == "ta" else None
    return f"{table[key]} / {english}" if table else english


def _price_lines(b: Bid, rng: random.Random) -> list[str]:
    tot = rng.choice(["Total price for the complete scope", "Total offer value", "Lump-sum price as per enquiry"])
    if b.tax_mode == "gst_incl":
        return [_label(b, "total", f"{tot}, inclusive of GST @ 18%: {money(b, b.printed_total, False)}")]
    if b.tax_mode == "gst_line":
        return [_label(b, "basic", f"Basic price (ex-GST): {money(b, b.ex_tax)}"),
                _label(b, "gst", f"GST @ 18%: {money(b, round(b.ex_tax * GST), False)}"),
                _label(b, "grand", f"Grand total including GST: {money(b, b.printed_total, False)}")]
    if b.tax_mode == "net":
        return [_label(b, "total", f"{tot}, excluding VAT, import duties and local taxes: {money(b, b.ex_tax)}")]
    return [_label(b, "total", f"{tot} (ex-GST): {money(b, b.ex_tax)}"), "GST @ 18% extra as applicable at the time of supply."]


def _scope_lines(b: Bid, rng: random.Random) -> list[str]:
    out = []
    for line in SCOPE:
        kind, amt = b.scope.get(line, ("incl", None))
        d = SCOPE_DESC[line]
        if kind == "incl":
            s = rng.choice(SCOPE_INCL[line])
        elif kind == "priced":
            s = rng.choice([f"{d}: not included in the above price; if required, add {money(b, amt)}.",
                            f"{d} is excluded. Price for the same, if ordered: {money(b, amt)} extra."])
        else:
            s = rng.choice([f"{d}: excluded from our scope.", f"{d}: not included; charges at actuals, billed separately.",
                            f"{d}: by purchaser."])
        out.append(_label(b, line, s))
    return out


def _terms(b: Bid, rng: random.Random) -> list[str]:
    lines = [
        _label(b, "delivery", rng.choice([f"Delivery: {b.delivery} weeks from receipt of approved drawings.",
                                          f"Delivery period {b.delivery} weeks after PO and drawing approval."])),
        _label(b, "validity", rng.choice([f"This offer is valid for {b.validity} days.",
                                          f"Validity: {b.validity} days from the date of quotation."])),
        _label(b, "warranty", f"Warranty: {b.warranty} months from commissioning."),
        _label(b, "payment", f"Payment terms: {b.advance}% advance with PO, balance against delivery."),
    ]
    if b.collusion:
        lines.append(b.collusion)
    lines.append(f"Contact: sales desk, {b.contact} (synthetic)")
    return lines


def _header(b: Bid, display: str, pkg: str, rev_of: str | None) -> list[str]:
    tax_id = "GSTIN: 33SYNTH0000X1Z0 (synthetic placeholder)" if b.currency == "INR" else "VAT reg.: SYNTHETIC-0000 (placeholder)"
    lines = [f"Quotation - {display}"]
    if rev_of:
        lines.append(f"Revision 1: this revised offer supersedes our quotation {rev_of} in full.")
    return lines + [f"Ref: {b.ref}   Date: {b.date}   Enquiry: {pkg}", tax_id, ""]


def _boq_table(b: Bid) -> Table:
    fmt = (lambda v: indian(v)) if b.currency == "INR" and b.numbers != "western" else (lambda v: western(v))
    rows = [[str(i), d, str(q), fmt(u), fmt(q * u)] for i, (d, q, u) in enumerate(b.boq, 1)]
    merged = {}
    if b.tax_mode == "gst_line":
        tail = [["Basic total (ex-GST)", fmt(b.ex_tax)], ["GST @ 18%", fmt(round(b.ex_tax * GST))],
                ["Grand total including GST", fmt(b.printed_total)]]
    else:
        tail = [["Total (ex-GST)" if b.currency == "INR" else "Total (excl. VAT and duties)", fmt(b.ex_tax)]]
    for t in tail:
        merged[len(rows)] = 4
        rows.append(t)
    return Table(["Item", "Description", "Qty", f"Unit price ({b.currency})", f"Amount ({b.currency})"], rows,
                 [34, 220, 40, 100, 101], merged, group=f"Price schedule - {b.currency}")


def render_bid(b: Bid, folder: Path, pkg: str, seed: str) -> list[str]:
    """Write the bid file(s); return the file names (earlier superseded offer first)."""
    files = []
    if b.revised_from is not None:
        k = b.revised_from / b.ex_tax
        orig = replace(b, boq=scale_boq(b.boq, k, 10 if b.currency != "INR" else 100), revised_from=None, duplicate=None,
                       date="2026-11-02")
        files += _write(orig, folder, pkg, seed + "-orig", f"bid_{b.slug}_original", None)
        files += _write(replace(b, ref=b.ref + "/R1"), folder, pkg, seed, f"bid_{b.slug}_rev1", orig.ref)
    else:
        files += _write(b, folder, pkg, seed, f"bid_{b.slug}", None)
    if b.duplicate:
        files += _write(b, folder, pkg, seed, f"bid_{b.slug}_resent", None, display=b.duplicate)
    return files


def _write(b: Bid, folder: Path, pkg: str, seed: str, stem: str, rev_of: str | None, display: str | None = None) -> list[str]:
    rng = random.Random(seed)
    display = display or b.name + SYN
    if b.style == "xlsx":
        name = f"{stem}.xlsx"
        write_xlsx(folder / name, [("Offer", _xlsx_rows(b, display, pkg, rev_of, rng), _xlsx_merges(b), set())])
        return [name]
    blocks: list = [Text(s) for s in _header(b, display, pkg, rev_of)]
    blocks.append(Text("Commercial offer", size=12))
    if b.style == "table":
        blocks.append(_boq_table(b))
        if b.tax_mode == "gst_extra":
            blocks.append(Text("GST @ 18% extra as applicable at the time of supply."))
    else:
        blocks += [Text(s) for s in _price_lines(b, rng)]
    blocks += [Text(s) for s in _scope_lines(b, rng)]
    blocks += ["PAGE", Text("Terms and conditions", size=12)] + [Text(s) for s in _terms(b, rng)]
    name = f"{stem}.pdf"
    path = folder / name
    if b.scan is not None:
        tmp = folder / f".{stem}.born.pdf"
        render_pdf(tmp, blocks)
        scan_pdf(tmp, path, rotate=b.scan)
        tmp.unlink()
    else:
        render_pdf(path, blocks, rotate=90 if b.style == "rotated" else 0)
    return [name]


def _xlsx_rows(b: Bid, display: str, pkg: str, rev_of: str | None, rng: random.Random) -> list[list]:
    rows: list[list] = [[s] for s in _header(b, display, pkg, rev_of)]
    rows.append(["Item", "Description", "Qty", f"Unit price ({b.currency})", f"Amount ({b.currency})"])
    rows += [[i, d, q, u, q * u] for i, (d, q, u) in enumerate(b.boq, 1)]
    if b.tax_mode == "gst_line":
        rows += [["Basic total (ex-GST)", None, None, None, b.ex_tax], ["GST @ 18%", None, None, None, round(b.ex_tax * GST)],
                 ["Grand total including GST", None, None, None, b.printed_total]]
    else:
        rows.append(["Total price (ex-GST)" if b.currency == "INR" else "Total price (excl. VAT and duties)",
                     None, None, None, b.ex_tax])
        if b.tax_mode == "gst_extra":
            rows.append(["GST @ 18% extra as applicable at the time of supply."])
    rows += [[s] for s in _scope_lines(b, rng)] + [[s] for s in _terms(b, rng)] + [[_BANNER_XLSX]]
    return rows


_BANNER_XLSX = "_SYNTHETIC TEST DOCUMENT (blind set v2) - fictional company, not a real offer"


def _xlsx_merges(b: Bid) -> list[str]:
    first = len(_header(b, "x", "x", "r" if b.revised_from is not None else None)) + 1 + len(b.boq) + 1
    n = 3 if b.tax_mode == "gst_line" else 1
    return [f"A{first + i}:D{first + i}" for i in range(n)]

