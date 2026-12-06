"""Step 6, A8-02..A8-05. Synthetic datasheets only (_SYNTHETIC); no model, no network."""
import numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.agents.a7_delivery_risk import network as net
from app.agents.a8_alternatives.agent import AlternativesAgent, product_lead_time
from app.config import REPO_ROOT
from app.parsing.pdf import parse_pdf
from app.rules.submittal_rules import COMPLIES, MISSING, NEEDS_REVIEW

_SYNTHETIC = True
D = REPO_ROOT / "sample_docs"
SPEC = parse_pdf(D / "spec_26_13_00_MV_switchgear.pdf")
LIB = [(parse_pdf(p), {}) for p in sorted((D / "datasheets").glob("*.pdf"))]


def make_pdf(path, lines):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return parse_pdf(path)


def ds(tmp_path, name, type_test="IEC 62271-200, certificate TT-1 available", lead=None, maker="Tailspin Power (synthetic)"):
    lines = [f"Product datasheet - {name}", f"Manufacturer: {maker}", "Category: switchgear", "Rated voltage: 17.5 kV",
             "Short-circuit withstand: 31.5 kA for 3 s", "Main bus continuous current: 2000 A", "Enclosure: IP4X",
             "Ambient temperature rating: 55 C", f"Type test: {type_test}"]
    if lead:
        lines.append(f"Lead time: {lead}")
    return make_pdf(tmp_path / f"{name.split()[0]}.pdf", lines)


def _tt(env, product):
    alt = next(a for a in env.result["alternatives"] if a["product"] == product)
    return next(c for c in alt["checks"] if c["parameter"] == "Type-test certificate")


# ------------------------------------------------------------------ A8-02
def test_type_test_without_standard_goes_through_decide_special(tmp_path):
    d = ds(tmp_path, "NoStd NS-1 (synthetic)", type_test="as per manufacturer practice")
    e = AlternativesAgent().run("SWG-01", SPEC, [(d, {})])
    c = _tt(e, "NoStd NS-1 (synthetic)")
    assert c["verdict"] == MISSING and c["rule"] == "no standard stated"


def test_type_test_to_follow_is_missing_and_iec_complies(tmp_path):
    later = ds(tmp_path, "Later LT-1 (synthetic)", type_test="certificate to follow")
    good = ds(tmp_path, "Good GD-1 (synthetic)")
    e = AlternativesAgent().run("SWG-01", SPEC, [(later, {}), (good, {})])
    assert _tt(e, "Later LT-1 (synthetic)")["verdict"] == MISSING
    assert _tt(e, "Good GD-1 (synthetic)")["verdict"] == COMPLIES
    av = AlternativesAgent().run("SWG-01", SPEC, LIB)
    assert _tt(av, "ArcVault AV-15 (synthetic)")["verdict"] == NEEDS_REVIEW          # IEEE vs IEC unchanged


# ------------------------------------------------------------------ A8-03
def test_lead_time_per_product_from_datasheet(tmp_path):
    fast = ds(tmp_path, "Fast FA-1 (synthetic)", lead="20 weeks from approved drawings")
    slow = ds(tmp_path, "Slow SL-1 (synthetic)", lead="30 weeks from approved drawings")
    e = AlternativesAgent().run("SWG-01", SPEC, [(fast, {}), (slow, {})])
    lt = {a["product"]: a["lead_time"] for a in e.result["alternatives"]}
    assert lt["Fast FA-1 (synthetic)"]["quoted_weeks"] == 20 and lt["Slow SL-1 (synthetic)"]["quoted_weeks"] == 30
    assert lt["Fast FA-1 (synthetic)"]["source"] == "datasheet" and lt["Fast FA-1 (synthetic)"]["source_ids"]
    src = next(s for s in e.sources if s["id"] == lt["Fast FA-1 (synthetic)"]["source_ids"][0])
    assert "Lead time" in src["quote"] and src["verified"]


def test_lead_time_from_quote_with_vendor_shift(tmp_path):
    d = ds(tmp_path, "Quoted QT-1 (synthetic)")
    hist = [{"quoted_weeks": 10, "actual_weeks": 15}] * 8
    e = AlternativesAgent().run("SWG-01", SPEC, [(d, {"quote_text": "Delivery 24 weeks from PO", "vendor": "Vendor Q (synthetic)",
                                                      "vendor_history": hist})])
    lt = e.result["alternatives"][0]["lead_time"]
    assert lt["source"] == "quote" and lt["quoted_weeks"] == 24
    assert lt["expected_weeks"] > 24 and lt["vendor_shift"]["n"] == 8 and "later" in lt["vendor_shift"]["text"]


def test_no_stated_lead_time_falls_back_to_category():
    e = AlternativesAgent().run("SWG-01", SPEC, LIB)
    for a in e.result["alternatives"]:
        assert a["lead_time"]["source"] == "category" and a["lead_time"]["quoted_weeks"] is None


def test_product_lead_time_unreadable():
    assert product_lead_time(None) is None


# ------------------------------------------------------------------ A8-04
def test_specified_product_excluded():
    e = AlternativesAgent().run("SWG-01", SPEC, LIB, specified={"part_number": "MX-17", "manufacturer": "Northwind Electric (synthetic)"})
    names = [a["product"] for a in e.result["alternatives"]]
    assert "MetalClad MX-17 (synthetic)" not in names
    assert e.result["excluded"] == [{"product": "MetalClad MX-17 (synthetic)", "datasheet": "datasheet_MX17_synthetic.pdf",
                                     "reason": "specified product (part number and manufacturer match)"}]


def test_same_part_number_other_maker_not_excluded():
    e = AlternativesAgent().run("SWG-01", SPEC, LIB, specified={"part_number": "MX-17", "manufacturer": "Contoso Power (synthetic)"})
    assert "MetalClad MX-17 (synthetic)" in [a["product"] for a in e.result["alternatives"]] and e.result["excluded"] == []


# ------------------------------------------------------------------ A8-05
def _network():
    nodes = [net.Node("SWG", 150, 10), net.Node("COM", 160, 20)]
    links = [net.Link("SWG", "COM")]
    samples = {"SWG": np.full(400, 200.0), "COM": np.full(400, 160.0)}
    return {"nodes": nodes, "links": links, "samples": samples, "item": "SWG", "current_lead_weeks": 28}


def test_days_saved_via_a7(tmp_path):
    fast = ds(tmp_path, "Fast FA-1 (synthetic)", lead="20 weeks")
    slow = ds(tmp_path, "Slow SL-1 (synthetic)", lead="30 weeks")
    nw = _network()
    e = AlternativesAgent().run("SWG-01", SPEC, [(fast, {}), (slow, {})], network=nw)
    alts = {a["product"]: a for a in e.result["alternatives"]}
    want = net.recovery_effect(nw["nodes"], nw["links"], nw["samples"], "SWG", nw["samples"]["SWG"] - 56,
                               action="switch to Fast FA-1 (synthetic)")
    assert alts["Fast FA-1 (synthetic)"]["project_days_saved"] == want["project_days_saved_p80"] > 0
    assert alts["Fast FA-1 (synthetic)"]["schedule_effect"]["finish_p80_before"] == want["finish_p80_before"]
    assert alts["Slow SL-1 (synthetic)"]["project_days_saved"] < 0


def test_days_saved_needs_network(tmp_path):
    fast = ds(tmp_path, "Fast FA-1 (synthetic)", lead="20 weeks")
    a = AlternativesAgent().run("SWG-01", SPEC, [(fast, {})]).result["alternatives"][0]
    assert a["project_days_saved"] is None and "network" in a["schedule_note"]
