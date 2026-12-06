"""Bid model, wording and rendering for the generation-3 blind sets (W3). Written for v3: new vendors, equipment, currencies,
layouts and wording. It reuses only the drawing primitives (PDF/XLSX writers, number grouping) and the independent
truth leveler `level`/`decide` of generation 2 (truth policy is documented in blind_v2_bids.py, unchanged: ex-tax basis,
dated FX, vendor-stated or peer-median adders, 1% tie band per ADR 0007).

New in v3: letters in prose, summary-box and reordered-column tables, two-part (technical / price) bids, French / German /
Spanish labels, Swiss and space-grouped numbers, crore wording, AED/CHF/SAR with a supplied rate and SGD/JPY/AUD without one,
multi-sheet XLSX with title rows, skewed + noisy low-resolution scans, ARO/ex-works/DAP wording, VAT 5% extra.
Everything is synthetic and marked _SYNTHETIC.
"""
from __future__ import annotations

import io
import random
from dataclasses import dataclass, replace
from pathlib import Path

import blind_v2_render as R
from blind_v2_bids import GST, SCOPE, SCOPE_DESC, SYN, Bid, scale_boq
from blind_v2_render import Table, Text, indian, render_pdf, western, write_xlsx

R.BANNER = "_SYNTHETIC TEST DOCUMENT (blind set v3) - fictional company, not a real offer"
BANNER_X = R.BANNER

FX3 = {"AED": {"rate": 22.65, "as_of": "2026-11-30", "source": "_SYNTHETIC fixed rate (blind set v3)"},
       "SAR": {"rate": 22.20, "as_of": "2026-11-30", "source": "_SYNTHETIC fixed rate (blind set v3)"},
       "CHF": {"rate": 94.10, "as_of": "2026-11-30", "source": "_SYNTHETIC fixed rate (blind set v3)"},
       "USD": {"rate": 83.40, "as_of": "2026-11-30", "source": "_SYNTHETIC fixed rate (blind set v3)"},
       "EUR": {"rate": 90.90, "as_of": "2026-11-30", "source": "_SYNTHETIC fixed rate (blind set v3)"}}
HIDDEN3 = {"SGD": 62.40, "JPY": 0.56, "AUD": 54.80}
ITEMS3 = {
    "33 kV GIS switchgear": [("33 kV GIS incomer bay", 2), ("33 kV GIS feeder bay", 6), ("33 kV GIS bus-section bay", 1),
                             ("GIS protection and control cubicle", 3)],
    "Precision cooling units": [("Chilled-water CRAH unit 80 kW", 10), ("Condenser skid", 4), ("Controls and BMS gateway", 1)],
    "Fire suppression skid": [("Clean-agent cylinder bank", 6), ("Detection and release panel", 2), ("Piping and nozzles lot", 1)],
    "Centrifugal pump sets": [("Chilled-water pump 250 kW", 4), ("Condenser-water pump 160 kW", 4), ("Base frame and coupling guard", 8)],
    "Solar string inverters": [("String inverter 100 kW", 24), ("AC combiner box", 6), ("Monitoring gateway", 2)],
    "Cable containment": [("Perforated cable tray 300 mm, per metre", 900), ("Ladder rack 600 mm, per metre", 450),
                          ("Tray fittings lot", 1)],
    "Variable frequency drives": [("VFD 90 kW IP54", 8), ("VFD 160 kW IP54", 4), ("Line reactor 160 kW", 4), ("Programming kit", 1)],
}
VENDORS3 = ["Aurelius Controls Pvt Ltd", "Bharani Hydro Machines", "Cobalt Ridge Energy LLC", "Dunmore Thermal Ltd",
            "Elmstead Cooling GmbH", "Fathom Marine Electric Co", "Gopuram Pumps & Valves (P) Ltd", "Hargreave Industrial Ltd",
            "Indrani Power Tech", "Juniper Bay Systems Inc", "Kestrel Drives AG", "Lotus Delta Fabricators",
            "Marigold Switch Co", "Narmada Heavy Electricals Pvt Ltd", "Orchid Point Mechanical", "Pinnacle Rim Engineering FZE",
            "Quasar Air Systems Pvt. Ltd.", "Rampart Fire Safety Ltd", "Sapphire Valley Cables Pvt Ltd", "Tessellate Power Pte Ltd",
            "Umber Coast Engineering SA", "Vantage Loop Controls", "Willowmere Technik GmbH", "Xylem Ridge Energy Ltd"]
LABELS = {
    "fr": {"total": "Prix total", "delivery": "Délai de livraison", "validity": "Validité", "warranty": "Garantie",
           "payment": "Paiement", "freight": "Transport", "commissioning": "Mise en service", "fat": "Essai en usine",
           "spares": "Pièces de rechange"},
    "de": {"total": "Gesamtpreis", "delivery": "Lieferzeit", "validity": "Gültigkeit", "warranty": "Gewährleistung",
           "payment": "Zahlung", "freight": "Fracht", "commissioning": "Inbetriebnahme", "fat": "Werksabnahme",
           "spares": "Ersatzteile"},
    "es": {"total": "Precio total", "delivery": "Plazo de entrega", "validity": "Validez", "warranty": "Garantía",
           "payment": "Pago", "freight": "Flete", "commissioning": "Puesta en marcha", "fat": "Prueba en fábrica",
           "spares": "Repuestos"},
}
INCL = {
    "freight": ["Delivered at Place (DAP) project site: freight and insurance are part of the offer.",
                "Price is DAP site; carriage to the project is included.", "Carriage paid to site, no extra freight charge."],
    "commissioning": ["Supervision of installation and commissioning by our engineers is included.",
                      "Site commissioning is carried out by us at no extra cost."],
    "fat": ["Factory acceptance testing with the purchaser's representative present is part of this price.",
            "FAT (purchaser-witnessed) is included in the quoted amount."],
    "spares": ["Two years' recommended operating spares are supplied with the equipment.",
               "Operational spares for 24 months are in the price."],
}
CAT3 = {"letter", "summary_box", "cols", "two_part", "fr", "de", "es", "xlsx_multi", "plain3", "rotated"}


@dataclass
class Bid3(Bid):
    layout: str = "plain3"
    skew: float = 0.0
    scan_dpi: int = 110


def grp(b: Bid3, amount: float, decimals: int = 0) -> str:
    n = b.numbers
    if n == "swiss":
        return f"{amount:,.2f}".replace(",", "'")
    if n == "space":
        return f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    if n == "european":
        return R.european(amount)
    if n == "indian":
        return indian(amount)
    return western(amount, 2 if b.currency != "INR" else decimals)


def money3(b: Bid3, amount: float, allow_words: bool = True) -> str:
    if b.currency == "INR" and allow_words and round(amount) % 10000 == 0:
        if b.numbers == "crore" and amount >= 1e7:
            return f"Rs. {amount / 1e7:.4f} crore"
        if b.numbers == "lakh":
            return f"INR {amount / 1e5:.2f} lakh"
    if b.currency == "INR":
        return ("Rs. " if b.numbers == "crore" else "INR ") + (grp(b, amount) if b.numbers not in ("crore", "lakh") else indian(amount))
    return f"{b.currency} {grp(b, amount)}"


def _fix_numbers(b: Bid3) -> None:
    if b.currency == "INR" and b.numbers in ("swiss", "space", "european"):
        b.numbers = "indian"


def _lbl(b: Bid3, key: str, english: str) -> str:
    table = LABELS.get(b.layout)
    return f"{table[key]} / {english}" if table else english


def _tax_note(b: Bid3) -> str:
    if b.currency == "INR":
        return "GST @ 18% extra as applicable at the time of supply."
    return {"AED": "UAE VAT at 5% extra, if applicable.", "SAR": "Saudi VAT at 15% extra, if applicable."}.get(
        b.currency, "Any VAT, import duty and local taxes are extra and for the account of the buyer.")


def price_lines(b: Bid3, rng: random.Random) -> list[str]:
    if b.tax_mode == "gst_incl":
        return [_lbl(b, "total", f"Our all-inclusive lump sum, GST @ 18% included, is {money3(b, b.printed_total, False)}.")]
    if b.tax_mode == "gst_line":
        return [_lbl(b, "total", f"Net price before tax: {money3(b, b.ex_tax)}"),
                f"Goods and Services Tax @ 18%: {money3(b, round(b.ex_tax * GST), False)}",
                f"Amount payable inclusive of tax: {money3(b, b.printed_total, False)}"]
    if b.currency != "INR":
        return [_lbl(b, "total", f"Total contract price, {rng.choice(['ex-works value', 'net of all taxes and duties'])}: "
                                 f"{money3(b, b.ex_tax)}"), _tax_note(b)]
    return [_lbl(b, "total", f"Lump sum offer price before GST: {money3(b, b.ex_tax)}"), _tax_note(b)]


def scope_lines(b: Bid3, rng: random.Random) -> list[str]:
    out = []
    for line in SCOPE:
        kind, amt = b.scope.get(line, ("incl", None))
        d = SCOPE_DESC[line]
        if kind == "incl":
            s = rng.choice(INCL[line])
        elif kind == "priced":
            s = rng.choice([f"{d} - not part of the base price. Optional add-on: {money3(b, amt)}.",
                            f"Excluded from scope: {d}. If the buyer requires it we charge {money3(b, amt)} additionally."])
        else:
            s = rng.choice([f"{d}: kindly note this is not in our offer.", f"{d} - outside our scope of supply; to be arranged by buyer.",
                            f"{d}: excluded, chargeable on actual basis."])
        out.append(_lbl(b, line, s))
    return out


def terms(b: Bid3, rng: random.Random) -> list[str]:
    lines = [_lbl(b, "delivery", rng.choice([f"Delivery lead time: {b.delivery} weeks ARO (after receipt of order and approved drawings).",
                                              f"Ex-works despatch {b.delivery} weeks from the date of drawing approval."])),
             _lbl(b, "validity", rng.choice([f"Offer remains open for acceptance for {b.validity} days from the date of this letter.",
                                              f"Prices held for {b.validity} calendar days."])),
             _lbl(b, "warranty", rng.choice([f"Guarantee period: {b.warranty} months from the date of energisation.",
                                              f"Warranty {b.warranty} months from commissioning."])),
             _lbl(b, "payment", f"Terms of payment: {b.advance}% along with the order, balance on despatch.")]
    if b.collusion:
        lines.append(b.collusion)
    lines.append(f"For clarifications call {b.contact} (synthetic).")
    return lines


def header(b: Bid3, display: str, pkg: str, rev_of: str | None) -> list[str]:
    ids = "GSTIN: 29SYNTH0000Q1Z5 (synthetic placeholder)" if b.currency == "INR" else "Trade licence: SYN-0000 (placeholder)"
    lines = [f"{display}", "Techno-commercial offer"]
    if rev_of:
        lines.append(f"REVISED OFFER (Rev 2). Replaces our earlier offer {rev_of}; please disregard that document.")
    return lines + [f"Our reference {b.ref} dated {b.date}; your enquiry {pkg}", ids, ""]


def _boq_cols(b: Bid3) -> Table:
    unit = "Nos"
    rows = [[str(i), d, unit, str(q), grp(b, u), grp(b, q * u)] for i, (d, q, u) in enumerate(b.boq, 1)]
    merged = {}
    if b.tax_mode == "gst_line":
        tail = [["Sub-total before tax", grp(b, b.ex_tax)], ["GST 18%", grp(b, round(b.ex_tax * GST))],
                ["Total payable", grp(b, b.printed_total)]]
    else:
        tail = [["Sub-total before tax" if b.currency == "INR" else "Total (excl. taxes and duties)", grp(b, b.ex_tax)]]
    for t in tail:
        merged[len(rows)] = 5
        rows.append(t)
    return Table(["Sl", "Description of goods", "UoM", "Qty", f"Rate ({b.currency})", f"Value ({b.currency})"], rows,
                 [26, 190, 34, 34, 100, 111], merged, group="Price schedule")


REV = 2          # generator revision: 1 printed "Basis of price: Ex-works" on every foreign summary box, even when the scope text said
                 # freight was included (a self-contradicting document); 2 points to the scope text instead. eval/blind_v3 was made with 1.


def _summary_box(b: Bid3) -> Table:
    basis = "Ex-works" if b.currency != "INR" else "FOR site"
    rows = [["Basis of price", basis if REV < 2 else "As stated in the scope below"]]
    if b.tax_mode == "gst_incl":
        rows.append(["Total price incl. GST", money3(b, b.printed_total, False)])
    elif b.tax_mode == "gst_line":
        rows += [["Net price", money3(b, b.ex_tax)], ["GST 18%", money3(b, round(b.ex_tax * GST), False)],
                 ["Gross price", money3(b, b.printed_total, False)]]
    else:
        rows.append(["Total price (taxes extra)", money3(b, b.ex_tax)])
    return Table(["Particulars", "Value"], rows, [250, 245], group="Price summary")


def _blocks(b: Bid3, display: str, pkg: str, rev_of: str | None, rng: random.Random) -> list:
    head = [Text(s, size=12 if i == 0 else 10) for i, s in enumerate(header(b, display, pkg, rev_of))]
    prices = [Text(s) for s in price_lines(b, rng)]
    scope = [Text(s) for s in scope_lines(b, rng)]
    tl = [Text(s) for s in terms(b, rng)]
    lay = b.layout
    if lay == "letter":
        intro = [Text("Dear Sir / Madam,"), Text("Thank you for your enquiry. We are pleased to submit our offer as under."), Text("")]
        return head + intro + prices + [Text("")] + scope + ["PAGE"] + tl + [Text(""), Text("Yours faithfully,"), Text("Sales Manager")]
    if lay == "summary_box":
        note = [Text(_tax_note(b))] if b.tax_mode in ("gst_extra", "net") else []
        return head + [_summary_box(b), Text("")] + note + scope + tl
    if lay == "cols":
        note = [Text(_tax_note(b))] if b.tax_mode in ("gst_extra", "net") else []
        return head + [_boq_cols(b)] + note + scope + ["PAGE"] + tl
    if lay == "two_part":
        return (head + [Text("PART A - TECHNICAL AND SCOPE (no prices in this part)", size=11)] + scope + ["PAGE"] +
                [Text("PART B - PRICE BID", size=11)] + prices + ["PAGE"] + [Text("PART C - COMMERCIAL TERMS", size=11)] + tl)
    return head + prices + scope + ["PAGE"] + tl


def xlsx_rows(b: Bid3, display: str, pkg: str, rev_of: str | None, rng: random.Random) -> list[tuple]:
    cover = [[s] for s in header(b, display, pkg, rev_of)] + [[BANNER_X]]
    price: list[list] = [["PRICE SCHEDULE"], [], ["Sl", "Description", "Qty", f"Rate {b.currency}", f"Value {b.currency}"]]
    price += [[i, d, q, u, q * u] for i, (d, q, u) in enumerate(b.boq, 1)]
    if b.tax_mode == "gst_line":
        price += [["Sub-total", None, None, None, b.ex_tax], ["GST 18%", None, None, None, round(b.ex_tax * GST)],
                  ["Total payable", None, None, None, b.printed_total]]
    else:
        price += [["Total (taxes extra)" if b.tax_mode != "gst_incl" else "Total price incl. GST 18%", None, None, None,
                   b.printed_total]]
        price.append([_tax_note(b)])
    first = 3 + len(b.boq) + 1
    n = 3 if b.tax_mode == "gst_line" else 1
    merges = [f"A{first + i}:D{first + i}" for i in range(n)]
    tr = [[s] for s in scope_lines(b, rng)] + [[s] for s in terms(b, rng)]
    return [("Cover", cover, [], set()), ("Price", price, merges, set()), ("Terms", tr, [], set())]


def _skewed_scan(src: Path, dst: Path, dpi: int, skew: float, rotate: int, seed: str) -> None:
    import pymupdf
    from PIL import Image

    rng = random.Random(seed)
    born, out = pymupdf.open(src), pymupdf.open()
    for p in born:
        pix = p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        im = Image.frombytes("L", (pix.w, pix.h), pix.samples)
        if skew:
            im = im.rotate(skew, expand=False, fillcolor=255)
        px = im.load()
        for _ in range(pix.w * pix.h // 400):                       # speckle noise
            px[rng.randrange(pix.w), rng.randrange(pix.h)] = rng.randrange(0, 256)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=62)
        page = out.new_page(width=R.PAGE_W, height=R.PAGE_H)
        page.insert_image(page.rect, stream=buf.getvalue())
        if rotate:
            page.set_rotation(rotate)
    born.close()
    R._save(out, dst)


def write_one(b: Bid3, folder: Path, pkg: str, seed: str, stem: str, rev_of: str | None, display: str | None = None) -> str:
    rng = random.Random(seed)
    display = display or b.name + SYN
    if b.layout == "xlsx_multi":
        name = f"{stem}.xlsx"
        write_xlsx(folder / name, xlsx_rows(b, display, pkg, rev_of, rng))
        return name
    blocks = _blocks(b, display, pkg, rev_of, rng)
    name = f"{stem}.pdf"
    path = folder / name
    if b.scan is not None:
        tmp = folder / f".{stem}.born.pdf"
        render_pdf(tmp, blocks)
        _skewed_scan(tmp, path, b.scan_dpi, b.skew, b.scan, seed)
        tmp.unlink()
    else:
        render_pdf(path, blocks, rotate=90 if b.layout == "rotated" else 0)
    return name


def render_bid3(b: Bid3, folder: Path, pkg: str, seed: str) -> list[str]:
    files = []
    if b.revised_from is not None:
        k = b.revised_from / b.ex_tax
        orig = replace(b, boq=scale_boq(b.boq, k, 10 if b.currency != "INR" else 100), revised_from=None, duplicate=None,
                       date="2026-11-04", scan=None)
        files.append(write_one(orig, folder, pkg, seed + "-orig", f"offer_{b.slug}_first", None))
        files.append(write_one(replace(b, ref=b.ref + "/R2"), folder, pkg, seed, f"offer_{b.slug}_rev2", orig.ref))
    else:
        files.append(write_one(b, folder, pkg, seed, f"offer_{b.slug}", None))
    if b.duplicate:
        files.append(write_one(b, folder, pkg, seed, f"offer_{b.slug}_copy", None, display=b.duplicate))
    return files
