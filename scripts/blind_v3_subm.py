"""B-SUBM generation 3: spec + submittal pairs for the Submittal check (W3). Truth policy (general engineering, not agent behaviour):

- Numeric clause: COMPLIES when the offered value meets the limit after unit conversion (equal complies); DEVIATES when it does
  not; MISSING when absent or "to follow"/"TBA"; NEEDS_REVIEW when the datasheet gives the parameter only under a label that
  differs by a qualifier changing its meaning (peak vs rated, 0.5 s vs 1 s, in air vs in ground, ...).
- Standard clause (compliance with a named standard, certificate required): COMPLIES only when the datasheet names that
  standard; DEVIATES when it names a different or superseded one; MISSING when the datasheet is silent, gives only a blanket
  "conforms to applicable standards", or says the certificate is "to follow" (an unverifiable claim is never a pass).
- Witness / test clause (purchaser witnesses a test; a test is performed at a stated value): COMPLIES only when the datasheet
  accepts the witnessing or states the required test value; DEVIATES when it refuses or states a lower value; MISSING when silent.
- Overall: any mandatory DEVIATES/MISSING -> REVISE_AND_RESUBMIT; else anything not COMPLIES (NEEDS_REVIEW, or a deviation on a
  "preferably" clause) -> APPROVED_AS_NOTED; APPROVED only if every clause complies.
"""
from __future__ import annotations

import json
import random
from collections.abc import Callable
from pathlib import Path

from blind_v3_bids import R, _skewed_scan  # noqa: F401  (R sets the v3 banner)
from blind_v2_render import Table, Text, render_pdf

SEED = "W3-blind-v3-91ae27-S"
FAMILIES = {
    "11 kV power cable": ("IEC 60502-2", "IEC 60502-2:1997", [
        ("Short-circuit rating (1 s)", "kA", "min", [25, 31.5, 40], "Short-circuit rating (0.5 s)", 1.4, None),
        ("Continuous current rating, buried", "A", "min", [450, 520, 610], "Continuous current rating, in air", 1.25, ("kA", 0.001)),
        ("Conductor cross-section", "mm²", "min", [240, 300, 400], "Armour wire cross-section", 0.2, None),
        ("Overall diameter", "mm", "max", [55, 62, 70], "Conductor diameter", 0.6, ("cm", 0.1)),
        ("Nominal insulation thickness", "mm", "min", [3.4, 4.5, 5.5], None, 1, None)]),
    "Variable frequency drive": ("IEC 61800-5-1", "IEC 61800-5-1:2003", [
        ("Rated output power", "kW", "min", [90, 110, 160], "Peak output power", 1.5, ("MW", 0.001)),
        ("Efficiency at full load", "%", "min", [97, 98], "Efficiency at 50% load", 0.99, None),
        ("Input current THD", "%", "max", [5, 8], "Input voltage THD", 0.5, None),
        ("Overload capacity (60 s)", "%", "min", [110, 150], "Overload capacity (3 s)", 1.3, None),
        ("Acoustic noise at 1 m", "dB(A)", "max", [70, 75, 78], None, 1, None)]),
    "Centrifugal fire pump": ("NFPA 20", "NFPA 20 (2007 edition)", [
        ("Rated flow", "m³/h", "min", [150, 200, 300], "Flow at 150% duty point", 1.5, ("L/min", 16.667)),
        ("Rated head", "m", "min", [70, 90, 110], "Shut-off head", 1.3, ("bar", 0.0981)),
        ("Motor power", "kW", "min", [75, 90, 110], "Shaft power at duty point", 0.85, ("hp", 1.341)),
        ("Efficiency at duty point", "%", "min", [70, 75], "Efficiency at 150% flow", 0.9, None),
        ("Noise at 1 m", "dB(A)", "max", [85, 90], None, 1, None)]),
    "Precision air conditioner": ("ISO 5801", "ISO 5801:1997", [
        ("Total cooling capacity", "kW", "min", [60, 80, 100], "Sensible cooling capacity", 0.9, ("TR", 0.2843)),
        ("Airflow", "m³/h", "min", [14000, 18000], "Airflow at minimum fan speed", 0.5, None),
        ("Sound pressure level at 2 m", "dB(A)", "max", [62, 65, 68], "Sound power level", 1.3, None),
        ("Supply air temperature", "°C", "max", [18, 20, 22], None, 1, None),
        ("Power consumption at full load", "kW", "max", [22, 28], "Power consumption at part load", 0.6, ("W", 1000))]),
    "Solar string inverter": ("IEC 62109-1", "IEC 62109-1:2010 (withdrawn edition)", [
        ("Rated AC power", "kW", "min", [100, 110, 125], "Maximum AC power", 1.1, ("MW", 0.001)),
        ("Maximum efficiency", "%", "min", [98.4, 98.8], "European efficiency", 0.99, None),
        ("Upper MPPT voltage", "V", "min", [1000, 1100], None, 1, ("kV", 0.001)),
        ("Total harmonic distortion", "%", "max", [2, 3], None, 1, None),
        ("Operating ambient temperature", "°C", "min", [50, 55, 60], None, 1, None)]),
}
GLOSS = {
    "de": {"Rated": "Nenn", "power": "Leistung", "voltage": "Spannung", "current": "Strom", "Efficiency": "Wirkungsgrad",
           "flow": "Förderstrom", "head": "Förderhöhe", "Noise": "Geräusch", "noise": "Geräusch", "capacity": "Kapazität",
           "Warranty": "Gewährleistung", "Type test": "Typprüfung", "Routine test": "Stückprüfung", "temperature": "Temperatur"},
    "fr": {"Rated": "Nominal", "power": "puissance", "voltage": "tension", "current": "courant", "Efficiency": "Rendement",
           "flow": "débit", "head": "hauteur", "Noise": "Bruit", "noise": "bruit", "capacity": "capacité",
           "Warranty": "Garantie", "Type test": "Essai de type", "Routine test": "Essai individuel", "temperature": "température"},
}
VENDORS = ["Aurelius Controls", "Kestrel Drives AG", "Elmstead Cooling GmbH", "Gopuram Pumps & Valves", "Sapphire Valley Cables",
           "Willowmere Technik GmbH", "Xylem Ridge Energy", "Pinnacle Rim Engineering"]
SCENARIOS = [("all_comply", 8), ("numeric_deviation", 6), ("max_limit_exceeded", 3), ("value_missing", 4), ("to_follow", 3),
             ("qualifier_label", 5), ("optional_deviation", 3), ("witness_silent", 4), ("witness_refused", 2),
             ("standard_blanket", 4), ("standard_silent", 2), ("standard_older", 3), ("scanned", 5)]
WITNESS_SPEC = ["Routine tests on each unit shall be witnessed by the purchaser's inspector.",
                "The factory acceptance test shall be witnessed by the purchaser or his nominee."]
WARRANTY_NEED = [12, 18, 24, 36]


def _fmt(v: float) -> str:
    return f"{v:g}" if abs(v) < 1e5 else f"{v:,.0f}"


def _comply(rng: random.Random, op: str, limit: float) -> float:
    if rng.random() < 0.2:
        return limit
    return round(limit * (rng.uniform(1.05, 1.5) if op == "min" else rng.uniform(0.65, 0.95)), 2)


def _fail(rng: random.Random, op: str, limit: float) -> float:
    return round(limit * (rng.uniform(0.6, 0.92) if op == "min" else rng.uniform(1.06, 1.4)), 2)


def _num(rng: random.Random, p: tuple, status: str) -> tuple[str, tuple | None]:
    label, unit, op, vals, qlabel, qfac, conv = p
    limit = rng.choice(vals)
    word = rng.choice(["not less than", "minimum"]) if op == "min" else rng.choice(["not more than", "maximum"])
    spec = f"{label}: {word} {_fmt(limit)} {unit}."
    if status == "OPTIONAL_DEV":
        spec = f"{label}: preferably {'not less' if op == 'min' else 'not more'} than {_fmt(limit)} {unit}."
    if status == "MISSING_ABSENT":
        return spec, None
    if status == "MISSING_TBA":
        return spec, (label, rng.choice(["to follow", "TBA", "will be furnished after order", "under finalisation"]), "")
    if status == "NEEDS_REVIEW":
        return spec, (qlabel, _fmt(round(limit * qfac, 2)), unit)
    v = _fail(rng, op, limit) if status in ("DEVIATES", "OPTIONAL_DEV") else _comply(rng, op, limit)
    if conv and rng.random() < 0.5:
        return spec, (label, _fmt(round(v * conv[1], 4)), conv[0])
    return spec, (label, _fmt(v), unit)


def _special(rng: random.Random, kind: str, status: str, std: str, older: str) -> tuple[str, tuple | None]:
    if kind == "std":
        spec = rng.choice([f"The equipment shall comply with {std}. A type-test certificate shall be submitted.",
                           f"Design and manufacture in accordance with {std}; submit the type-test report."])
        val = {"COMPLIES": f"Type tested to {std}; certificate SYN-TT-{rng.randint(1000, 9999)} enclosed",
               "DEVIATES": f"Designed and tested to {older}",
               "MISSING_TBA": f"Type-test certificate for {std} to follow",
               "MISSING_BLANKET": rng.choice(["Conforms to all applicable international standards", "Complies with relevant IEC/ISO standards"])
               }.get(status)
        return spec, (None if val is None else ("Standards and type tests", val, ""))
    if kind == "witness":
        spec = rng.choice(WITNESS_SPEC)
        val = {"COMPLIES": rng.choice(["Purchaser witnessing of routine and acceptance tests accepted", "Customer inspector may attend all tests"]),
               "DEVIATES": rng.choice(["Tests performed by manufacturer; test reports supplied, no customer witnessing",
                                       "Internal quality department conducts tests; witnessing not offered"])}.get(status)
        return spec, (None if val is None else ("Test witnessing", val, ""))
    need = rng.choice(WARRANTY_NEED)
    spec = f"Warranty: minimum {need} months from commissioning."
    val = {"COMPLIES": f"{rng.choice([need, need + 12, need + 24])} months from commissioning",
           "DEVIATES": f"{need - 6} months from commissioning"}.get(status)
    return spec, (None if val is None else ("Warranty", val, ""))


def _plan(scn: str, rng: random.Random, n_num: int) -> tuple[list[str], dict[str, str]]:
    num = ["COMPLIES"] * n_num
    spc = {"std": "COMPLIES", "witness": "COMPLIES", "warranty": "COMPLIES"}
    i = rng.randrange(n_num)
    if scn in ("numeric_deviation", "max_limit_exceeded"):
        num[i] = "DEVIATES"
    elif scn == "value_missing":
        num[i] = "MISSING_ABSENT"
    elif scn == "to_follow":
        num[i] = "MISSING_TBA"
    elif scn == "qualifier_label":
        num[i] = "NEEDS_REVIEW"
    elif scn == "optional_deviation":
        num[i] = "OPTIONAL_DEV"
    elif scn == "witness_silent":
        spc["witness"] = "MISSING_ABSENT"
    elif scn == "witness_refused":
        spc["witness"] = "DEVIATES"
    elif scn == "standard_blanket":
        spc["std"] = rng.choice(["MISSING_BLANKET", "MISSING_TBA"])
    elif scn == "standard_silent":
        spc["std"] = "MISSING_ABSENT"
    elif scn == "standard_older":
        spc["std"] = "DEVIATES"
    return num, spc


def _status(st: str) -> str:
    return {"MISSING_ABSENT": "MISSING", "MISSING_TBA": "MISSING", "MISSING_BLANKET": "MISSING", "OPTIONAL_DEV": "DEVIATES"}.get(st, st)


def _overall(clauses: list[tuple]) -> str:
    mand = [_status(st) for _c, _s, _p, st in clauses if st != "OPTIONAL_DEV"]
    if any(s in ("DEVIATES", "MISSING") for s in mand):
        return "REVISE_AND_RESUBMIT"
    if any(_status(st) != "COMPLIES" for *_x, st in clauses):
        return "APPROVED_AS_NOTED"
    return "APPROVED"


def _one(idx: int, scn: str) -> tuple:
    rng = random.Random(f"{SEED}-{idx}")
    fams = sorted(FAMILIES)
    std_fam = rng.choice(fams)
    std, older, params = FAMILIES[std_fam]
    pool = list(params)
    if scn == "max_limit_exceeded":
        pool = [p for p in params if p[2] == "max"] or pool
    if scn == "qualifier_label":
        pool = [p for p in params if p[4]] or pool
    num_st, spc = _plan(scn, rng, 4)
    chosen = rng.sample(pool, min(4, len(pool)))
    rest = [p for p in params if p not in chosen]
    chosen += rng.sample(rest, 4 - len(chosen))
    if scn in ("qualifier_label", "max_limit_exceeded"):                       # the flagged clause must use a suitable parameter
        key = next(p for p in chosen if (p[4] if scn == "qualifier_label" else p[2] == "max"))
        chosen.remove(key)
        chosen.insert(next(i for i, s in enumerate(num_st) if s != "COMPLIES"), key)
    clauses, ds = [], []
    for i, (p, st) in enumerate(zip(chosen, num_st, strict=False), 1):
        spec, val = _num(rng, p, st)
        clauses.append((f"3.{i}", spec, p[0], st))
        if val:
            ds.append(val)
    for j, kind in enumerate(["std", "witness", "warranty"]):
        spec, val = _special(rng, kind, spc[kind], std, older)
        clauses.append((f"4.{j + 1}", spec, kind, spc[kind]))
        if val:
            ds.append(val)
    rng.shuffle(ds)
    return std_fam, clauses, ds, rng


def _label(style: str, label: str) -> str:
    gl = GLOSS.get(style)
    if not gl:
        return label
    t = label
    for k, v in gl.items():
        t = t.replace(k, v)
    return f"{t} / {label}" if t != label else label


def make_subm(out: Path, write_truth: Callable[..., None]) -> None:
    d = out / "B-SUBM"
    plan = [s for s, n in SCENARIOS for _ in range(n)]
    random.Random(f"{SEED}-order").shuffle(plan)
    truth = []
    for idx, scn in enumerate(plan, 1):
        family, clauses, ds, rng = _one(idx, scn)
        sid = f"sub3_{idx:02d}"
        vendor = rng.choice(VENDORS)
        style = "plain" if scn == "scanned" else rng.choices(["plain", "table", "de", "fr", "rotated", "dots"], [30, 22, 12, 12, 10, 14])[0]
        item = f"ITEM3-{idx:02d}"
        spec_blocks: list = [Text(f"Technical specification {item}: {family} (synthetic project)", size=12),
                             Text("Project: Solar-plus-storage campus (synthetic)"), Text("Section 3 - Technical data", size=11)]
        for code, text, _p, _st in clauses:
            if code == "4.1":
                spec_blocks.append(Text("Section 4 - Standards, testing and warranty", size=11))
            spec_blocks.append(Text(f"{code}  {text}"))
        render_pdf(d / sid / "spec.pdf", spec_blocks)
        head: list = [Text(f"Technical data sheet - {vendor} (synthetic)", size=12), Text(f"Offered equipment: {family}, for {item}"), Text("")]
        rows = ds + [("Net weight", f"{rng.randint(300, 4800):,}", "kg"), ("Colour", "RAL 7035", "")]
        if style == "table":
            body: list = [Table(["Parameter", "Unit", "Guaranteed value"], [[lab, u or "-", val] for lab, val, u in rows],
                                [250, 70, 175], group="Guaranteed particulars")]
        elif style == "dots":
            body = [Text(f"{lab} ....... {val} {u}".strip()) for lab, val, u in rows]
        else:
            body = [Text(f"{_label(style, lab)}: {val}{(' ' + u) if u else ''}") for lab, val, u in rows]
        path = d / sid / "submittal.pdf"
        if scn == "scanned":
            tmp = d / sid / ".submittal.born.pdf"
            render_pdf(tmp, head + body)
            _skewed_scan(tmp, path, 140, rng.choice([-1.2, 0.0, 1.0]), rng.choice([0, 90]), f"{SEED}-{idx}")
            tmp.unlink()
        else:
            render_pdf(path, head + body, rotate=90 if style == "rotated" else 0)
        (d / sid / "item.json").write_text(json.dumps({"_SYNTHETIC": True, "item_code": item, "family": family}, indent=1), encoding="utf-8")
        truth.append({"id": sid, "item_code": item, "scenario": scn, "style": style, "family": family, "ocr_required": scn == "scanned",
                      "overall": _overall(clauses),
                      "clauses": [{"code": c, "parameter": p, "status": _status(st), "mandatory": st != "OPTIONAL_DEV"}
                                  for c, _t, p, st in clauses]})
    write_truth(d, truth, "B-SUBM", __doc__.split("Truth policy (general engineering, not agent behaviour):")[1].strip().replace("\n", " "))
