"""B-SUBM generation 2: 60 spec + submittal pairs (W10). Truth policy (general engineering, not agent behaviour):

- Clause status: COMPLIES when the offered value meets the limit after unit conversion (equal to a minimum/maximum
  complies); DEVIATES when it does not, when an older/different standard is offered, or when a required condition
  (purchaser witnessing) is refused; MISSING when the value is absent or "to follow"/"TBA"/"later" (BR-31);
  NEEDS_REVIEW when the datasheet gives the parameter only under a label that differs by a qualifier that changes its
  meaning (peak vs short-time, ONAF vs ONAN, typical vs guaranteed, eco vs double conversion, 50% vs full load, ...).
- Overall: any mandatory DEVIATES/MISSING -> REVISE_AND_RESUBMIT; else anything not COMPLIES (NEEDS_REVIEW or a deviation
  on an optional "preferably" clause) -> APPROVED_AS_NOTED; APPROVED only if every clause complies.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from blind_v2_render import SEED_BASE, Table, Text, render_pdf, scan_pdf

SEED = SEED_BASE + "-S"
# label, unit, op, spec values, qualifier label (None = no such variant), qualifier value factor, unit conversion
FAMILIES = {
    "MV switchgear": ("IEC 62271-200", [
        ("Rated voltage", "kV", "min", [12, 17.5, 24, 36], None, 1, None),
        ("Rated short-time withstand current (3 s)", "kA", "min", [25, 31.5, 40], "Peak withstand current", 2.5, None),
        ("Rated normal current of main busbar", "A", "min", [1250, 2000, 2500], None, 1, ("kA", 0.001)),
        ("Lightning impulse withstand voltage", "kV", "min", [75, 95, 125], "Power-frequency withstand voltage", 0.4, None),
        ("Ambient temperature rating", "°C", "min", [45, 50], None, 1, None),
    ]),
    "Distribution transformer": ("IEC 60076", [
        ("Rated power (ONAN)", "kVA", "min", [1600, 2000, 2500], "Rated power (ONAF)", 1.25, ("MVA", 0.001)),
        ("No-load loss", "W", "max", [1700, 2300, 2900], "Typical no-load loss", 0.95, ("kW", 0.001)),
        ("Load loss at 75 °C", "W", "max", [15000, 19000, 22000], "Typical load loss at 75 °C", 0.95, ("kW", 0.001)),
        ("Winding temperature rise", "K", "max", [55, 60], "Top-oil temperature rise", 0.9, None),
        ("Sound power level", "dB(A)", "max", [70, 72, 75], "Sound pressure level", 0.85, None),
    ]),
    "UPS system": ("IEC 62040-3", [
        ("Rated output power", "kVA", "min", [300, 400, 500], "Peak output power", 1.5, None),
        ("Efficiency in double-conversion mode", "%", "min", [95, 96], "Efficiency in eco mode", 1.03, None),
        ("Battery autonomy at full load", "min", "min", [10, 15], "Battery autonomy at 50% load", 2.2, None),
        ("Input current THD at full load", "%", "max", [3, 5], "Input current THD at 50% load", 0.8, None),
        ("Acoustic noise at 1 m", "dB(A)", "max", [70, 72], None, 1, None),
    ]),
}
NATIVE = {
    "hi": {
        "Rated voltage": "रेटेड वोल्टेज",
        "Rated short-time withstand current (3 s)": "अल्पकालिक सहन धारा",
        "Peak withstand current": "शिखर सहन धारा",
        "Rated normal current of main busbar": "मुख्य बसबार धारा",
        "Lightning impulse withstand voltage": "तड़ित आवेग सहन वोल्टेज",
        "Power-frequency withstand voltage": "पावर-आवृत्ति सहन वोल्टेज",
        "Ambient temperature rating": "परिवेश तापमान",
        "Rated power (ONAN)": "रेटेड क्षमता (ONAN)",
        "Rated power (ONAF)": "रेटेड क्षमता (ONAF)",
        "No-load loss": "शून्य-भार हानि",
        "Typical no-load loss": "सामान्य शून्य-भार हानि",
        "Load loss at 75 °C": "भार हानि",
        "Typical load loss at 75 °C": "सामान्य भार हानि",
        "Winding temperature rise": "वाइंडिंग तापमान वृद्धि",
        "Top-oil temperature rise": "शीर्ष तेल तापमान वृद्धि",
        "Sound power level": "ध्वनि शक्ति स्तर",
        "Sound pressure level": "ध्वनि दाब स्तर",
        "Rated output power": "रेटेड आउटपुट शक्ति",
        "Peak output power": "शिखर आउटपुट शक्ति",
        "Efficiency in double-conversion mode": "दक्षता",
        "Efficiency in eco mode": "इको मोड दक्षता",
        "Battery autonomy at full load": "बैटरी बैकअप",
        "Battery autonomy at 50% load": "50% भार पर बैटरी बैकअप",
        "Input current THD at full load": "इनपुट धारा THD",
        "Input current THD at 50% load": "50% भार पर इनपुट धारा THD",
        "Acoustic noise at 1 m": "ध्वनि स्तर",
        "Type test": "प्रकार परीक्षण",
        "Warranty": "वारंटी",
        "Factory acceptance test": "फैक्टरी स्वीकृति परीक्षण",
        "Degree of protection": "सुरक्षा स्तर",
    },
    "ta": {
        "Rated voltage": "மதிப்பிடப்பட்ட மின்னழுத்தம்",
        "Rated short-time withstand current (3 s)": "குறுகிய நேர தாங்கு மின்னோட்டம்",
        "Peak withstand current": "உச்ச தாங்கு மின்னோட்டம்",
        "Rated normal current of main busbar": "முதன்மை பஸ்பார் மின்னோட்டம்",
        "Lightning impulse withstand voltage": "மின்னல் உந்து தாங்கு மின்னழுத்தம்",
        "Power-frequency withstand voltage": "மின் அதிர்வெண் தாங்கு மின்னழுத்தம்",
        "Ambient temperature rating": "சுற்றுப்புற வெப்பநிலை",
        "Rated power (ONAN)": "மதிப்பிடப்பட்ட திறன் (ONAN)",
        "Rated power (ONAF)": "மதிப்பிடப்பட்ட திறன் (ONAF)",
        "No-load loss": "சுமையில்லா இழப்பு",
        "Typical no-load loss": "வழக்கமான சுமையில்லா இழப்பு",
        "Load loss at 75 °C": "சுமை இழப்பு",
        "Typical load loss at 75 °C": "வழக்கமான சுமை இழப்பு",
        "Winding temperature rise": "சுருள் வெப்ப உயர்வு",
        "Top-oil temperature rise": "மேல் எண்ணெய் வெப்ப உயர்வு",
        "Sound power level": "ஒலி திறன் அளவு",
        "Sound pressure level": "ஒலி அழுத்த அளவு",
        "Rated output power": "மதிப்பிடப்பட்ட வெளியீட்டு திறன்",
        "Peak output power": "உச்ச வெளியீட்டு திறன்",
        "Efficiency in double-conversion mode": "செயல்திறன்",
        "Efficiency in eco mode": "இகோ முறை செயல்திறன்",
        "Battery autonomy at full load": "மின்கல காப்பு நேரம்",
        "Battery autonomy at 50% load": "50% சுமையில் மின்கல காப்பு நேரம்",
        "Input current THD at full load": "உள்ளீட்டு மின்னோட்ட THD",
        "Input current THD at 50% load": "50% சுமையில் உள்ளீட்டு மின்னோட்ட THD",
        "Acoustic noise at 1 m": "ஒலி அளவு",
        "Type test": "வகை சோதனை",
        "Warranty": "உத்தரவாதம்",
        "Factory acceptance test": "தொழிற்சாலை ஏற்பு சோதனை",
        "Degree of protection": "பாதுகாப்பு நிலை",
    },
}
VENDORS = [
    "Kaveri Switchgear Works",
    "Brindavan Power Systems",
    "Velammal Transformers",
    "Halvorsen Grid AB",
    "Neelgiri Electro Controls",
    "Udaipur Powertech",
    "Coromandel Power Devices",
    "Ostrander Power LLC",
]
SCENARIOS = [
    ("all_comply", 12),
    ("numeric_deviation", 8),
    ("max_limit_exceeded", 4),
    ("value_missing", 5),
    ("to_follow", 5),
    ("qualifier_label", 8),
    ("optional_deviation", 4),
    ("qualifier_and_deviation", 4),
    ("standard_or_witness", 4),
    ("scanned", 6),
]


def _fmt(v: float) -> str:
    return f"{v:g}" if abs(v) < 1e5 else f"{v:,.0f}"


def _comply_value(rng, op, limit):
    if rng.random() < 0.25:
        return limit  # boundary: equal to the limit complies
    return round(limit * (rng.uniform(1.05, 1.6) if op == "min" else rng.uniform(0.6, 0.95)), 1)


def _fail_value(rng, op, limit):
    return round(limit * (rng.uniform(0.6, 0.92) if op == "min" else rng.uniform(1.06, 1.4)), 1)


def _num_clause(rng, p, status):
    """-> (spec line text, datasheet (label, value text, unit) or None, status)."""
    label, unit, op, vals, qlabel, qfac, conv = p
    limit = rng.choice(vals)
    word = "minimum" if op == "min" else "maximum"
    spec = f"{label}: {word} {_fmt(limit)} {unit}."
    if status == "OPTIONAL_DEV":
        spec = f"{label}: preferably {'not less' if op == 'min' else 'not more'} than {_fmt(limit)} {unit}."
    if status == "MISSING_ABSENT":
        return spec, None
    if status == "MISSING_TBA":
        return spec, (label, rng.choice(["to follow", "TBA", "will be submitted with GA drawings", "TBD"]), "")
    if status == "NEEDS_REVIEW":
        return spec, (qlabel, _fmt(round(limit * qfac, 1)), unit)
    v = _fail_value(rng, op, limit) if status in ("DEVIATES", "OPTIONAL_DEV") else _comply_value(rng, op, limit)
    if conv and rng.random() < 0.5:
        return spec, (label, _fmt(round(v * conv[1], 4)), conv[0])
    return spec, (label, _fmt(v), unit)


def _special(rng, kind, status, std):
    if kind == "ip":
        spec = "Degree of protection of enclosure: IP4X or better."
        val = {"COMPLIES": rng.choice(["IP54", "IP42", "IP4X", "IP55"]), "DEVIATES": rng.choice(["IP31", "IP2X"])}.get(status)
        return spec, (None if val is None else ("Degree of protection", val, ""))
    if kind == "std":
        spec = f"Type tested to {std}. Submit the type-test certificate."
        val = {
            "COMPLIES": f"{std}, certificate SYN-TT-{rng.randint(1000, 9999)} attached",
            "MISSING_TBA": f"{std} - certificate to follow",
            "DEVIATES": "IEC 60298 (certificate attached)",
        }.get(status)
        return spec, (None if val is None else ("Type test", val, ""))
    if kind == "warranty":
        need = rng.choice([18, 24, 36])
        spec = f"Warranty: minimum {need} months from commissioning."
        if status == "COMPLIES":
            m = rng.choice([need, need + 12, need + 24])
            val = f"{m // 12} years from commissioning" if m % 12 == 0 and rng.random() < 0.5 else f"{m} months from commissioning"
        elif status == "DEVIATES":
            val = f"{need - 6} months from commissioning"
        else:
            val = None
        return spec, (None if val is None else ("Warranty", val, ""))
    spec = "Factory acceptance test (FAT), witnessed by the purchaser, in vendor scope."
    val = {"COMPLIES": "included; purchaser may witness", "DEVIATES": "included (internal test, not witnessed by purchaser)"}.get(status)
    return spec, (None if val is None else ("Factory acceptance test", val, ""))


def _plan(scn: str, rng, n_num: int) -> tuple[list[str], list[str]]:
    """Status per numeric clause and per special clause (ip/std, warranty, fat)."""
    num = ["COMPLIES"] * n_num
    spc = ["COMPLIES"] * 3
    i = rng.randrange(n_num)
    if scn == "numeric_deviation":
        num[i] = "DEVIATES"
    elif scn == "value_missing":
        num[i] = "MISSING_ABSENT"
    elif scn == "to_follow":
        if rng.random() < 0.5:
            num[i] = "MISSING_TBA"
        else:
            spc[0] = "MISSING_TBA"
    elif scn in ("qualifier_label", "qualifier_and_deviation"):
        num[i] = "NEEDS_REVIEW"
        if scn == "qualifier_and_deviation":
            j = rng.choice([x for x in range(n_num) if x != i])
            num[j] = "DEVIATES"
    elif scn == "optional_deviation":
        num[i] = "OPTIONAL_DEV"
    elif scn == "standard_or_witness":
        spc[rng.choice([0, 2])] = "DEVIATES"
    return num, spc


def _one(idx: int, scn: str, k: int):
    rng = random.Random(f"{SEED}-{idx}")
    fams = sorted(FAMILIES) if scn != "max_limit_exceeded" else ["Distribution transformer", "UPS system"]
    family = rng.choice(fams)
    std, params = FAMILIES[family]
    num_st, spc_st = _plan("numeric_deviation" if scn == "max_limit_exceeded" else scn, rng, 4)
    if scn in ("qualifier_label", "qualifier_and_deviation", "max_limit_exceeded"):
        want = (lambda p: p[4]) if scn != "max_limit_exceeded" else (lambda p: p[2] == "max")
        key = rng.choice([p for p in params if want(p)])
        params = [key] + rng.sample([p for p in params if p is not key], 3)
        lead = "NEEDS_REVIEW" if scn != "max_limit_exceeded" else "DEVIATES"
        rest = [s for s in num_st if s != lead] + [s for s in num_st if s == lead][1:]
        num_st = [lead] + rest[:3]
        pairs = list(zip(params, num_st, strict=False))
        rng.shuffle(pairs)
        params, num_st = [p for p, _ in pairs], [s for _, s in pairs]
    else:
        params = rng.sample(params, 4)
    clauses, ds = [], []
    for i, (p, st) in enumerate(zip(params, num_st, strict=False), 1):
        spec, val = _num_clause(rng, p, st)
        clauses.append((f"1.{i}", spec, p[0], st))
        if val:
            ds.append(val)
    first = "ip" if family == "MV switchgear" else "std"
    specials = [(first if rng.random() < 0.5 else "std"), "warranty", "fat"]
    for j, (kind, st) in enumerate(zip(specials, spc_st, strict=False)):
        spec, val = _special(rng, kind, st, std)
        code = f"1.{len(params) + 1}" if j == 0 else f"2.{j}"
        clauses.append((code, spec, kind, st))
        if val:
            ds.append(val)
    rng.shuffle(ds)
    return family, std, clauses, ds, rng


def _status(st: str) -> str:
    return {"MISSING_ABSENT": "MISSING", "MISSING_TBA": "MISSING", "OPTIONAL_DEV": "DEVIATES"}.get(st, st)


def _overall(clauses) -> str:
    mand = [_status(st) for _c, _s, _p, st in clauses if st != "OPTIONAL_DEV"]
    if any(s in ("DEVIATES", "MISSING") for s in mand):
        return "REVISE_AND_RESUBMIT"
    if any(_status(st) != "COMPLIES" for *_x, st in clauses):
        return "APPROVED_AS_NOTED"
    return "APPROVED"


def _ds_label(style: str, label: str) -> str:
    if style in NATIVE:
        native = NATIVE[style].get(label) or NATIVE[style].get(label.split(" (")[0])
        if native:
            return f"{native} / {label}"
    return label


def make_subm(out: Path) -> None:
    from make_blind_v2 import _write_truth

    d = out / "B-SUBM"
    plan = [s for s, n in SCENARIOS for _ in range(n)]
    random.Random(f"{SEED}-order").shuffle(plan)
    truth, seen = [], {}
    for idx, scn in enumerate(plan, 1):
        k = seen[scn] = seen.get(scn, -1) + 1
        family, _std, clauses, ds, rng = _one(idx, scn, k)
        sid = f"sub2_{idx:02d}"
        vendor = rng.choice(VENDORS)
        style = "plain" if scn == "scanned" else rng.choices(["plain", "table", "hi", "ta", "rotated"], [45, 20, 12, 12, 11])[0]
        item = f"ITEM2-{idx:02d}"
        spec_blocks = [
            Text(f"Specification {item} - {family} (synthetic project)", size=12),
            Text(f"Project: Data Centre Campus West (synthetic)   Item: {item}"),
            Text("Part 1 - Technical requirements", size=11),
        ]
        for code, text, _p, _st in clauses:
            if code == "2.1":
                spec_blocks.append(Text("Part 2 - Commercial and scope requirements", size=11))
            spec_blocks.append(Text(f"{code} {text}"))
        render_pdf(d / sid / "spec.pdf", spec_blocks)
        head = [Text(f"Submittal {item}-01 - {vendor} (synthetic)", size=12), Text(f"Product data - {family} for {item}"), Text("")]
        extra = [("Weight", f"{rng.randint(900, 4800):,}", "kg"), ("Colour", "RAL 7035", "")]
        rows = ds + extra
        if style == "table":
            trows = [["Electrical and test data", "", ""]] + [[_ds_label("plain", lab), u or "-", val] for lab, val, u in rows]
            body: list = [
                Table(["Parameter", "Unit", "Guaranteed value"], trows, [260, 70, 165], merged={0: 3}, group="Guaranteed technical particulars")
            ]
        else:
            body = [Text(f"{_ds_label(style, lab)}: {val}{(' ' + u) if u else ''}") for lab, val, u in rows]
        path = d / sid / "submittal.pdf"
        if scn == "scanned":
            tmp = d / sid / ".submittal.born.pdf"
            render_pdf(tmp, head + body)
            scan_pdf(tmp, path, rotate=0 if k % 2 == 0 else 90)
            tmp.unlink()
        else:
            render_pdf(path, head + body, rotate=90 if style == "rotated" else 0)
        (d / sid / "item.json").write_text(json.dumps({"_SYNTHETIC": True, "item_code": item, "family": family}, indent=1), encoding="utf-8")
        truth.append(
            {
                "id": sid,
                "item_code": item,
                "scenario": scn,
                "style": style,
                "family": family,
                "ocr_required": scn == "scanned",
                "overall": _overall(clauses),
                "clauses": [{"code": c, "parameter": p, "status": _status(st), "mandatory": st != "OPTIONAL_DEV"} for c, _t, p, st in clauses],
            }
        )
    _write_truth(d, truth, "B-SUBM", __doc__.split("Truth policy (general engineering, not agent behaviour):")[1].strip().replace("\n", " "))
