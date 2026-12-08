"""
Builds an Indian test set for QUVI: two packages, each with its spec, three competing bids for the SAME scope (INR),
one revised bid, one supplier submittal, and the project schedule / procurement log. All companies are fictional and
marked "(synthetic)"; GSTINs use the placeholder PAN XXXXX0000X so they can never match a real business.
Run: python scripts/make_india_samples.py --out "<folder>"
"""
import argparse
import os

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

BANNER = "SYNTHETIC TEST DOCUMENT - fictional company, not a real offer"
PROJECT = "Tower B, Chennai (synthetic)"


def pdf(path: str, title: str, pages: list[list[str]]) -> None:
    c = canvas.Canvas(path, pagesize=A4)
    c.setAuthor("QUVI India test set")
    c.setTitle(title)
    w, h = A4
    for pno, lines in enumerate(pages, 1):
        c.setFont("Helvetica", 7)
        c.drawString(15 * mm, h - 10 * mm, BANNER)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(15 * mm, h - 20 * mm, title)
        y = h - 32 * mm
        for ln in lines:
            bold = ln.startswith("## ")
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 10)
            y -= 2 * mm if bold else 0
            c.drawString(15 * mm, y, ln[3:] if bold else ln)
            y -= 6 * mm
        c.setFont("Helvetica", 8)
        c.drawString(15 * mm, 10 * mm, f"Page {pno} of {len(pages)}")
        c.showPage()
    c.save()


# ------------------------------------------------------------------------------------------------ DG-01 generator
DG_SPEC = ("Section 26 32 13 - Diesel Generator Set 500 kVA (sample spec)", [
    [f"Project: {PROJECT}   Package: DG-01   Enquiry ref: TB/ENQ/DG-01/2026",
     "## Part 1 - Technical requirements",
     "1.1 Rated output: minimum 500 kVA (400 kW) at 0.8 power factor, prime rating.",
     "1.2 Output voltage: 415 V, 3 phase, 4 wire, 50 Hz.",
     "1.3 Emissions: CPCB IV+ compliant. Submit the CPCB IV+ type-approval certificate.",
     "1.4 Acoustic enclosure: noise level maximum 75 dB(A) at 1 m.",
     "1.5 Fuel tank: minimum 990 litres base tank (8 hours at full load).",
     "1.6 Alternator efficiency: minimum 94 %.",
     "1.7 AMF panel with automatic transfer switch (ATS), 800 A, 4 pole."],
    ["## Part 2 - Commercial and scope requirements",
     "2.1 Warranty: minimum 24 months from commissioning.",
     "2.2 Delivery: FOR site Chennai. Freight and unloading in vendor scope.",
     "2.3 Installation on purchaser's concrete pad, with exhaust piping up to 10 m, in vendor scope.",
     "2.4 Start-up, load bank test at full load for 4 hours and commissioning in vendor scope.",
     "2.5 Factory acceptance test (FAT), witnessed by the purchaser, in vendor scope.",
     "2.6 Required on site: 15 June 2027.",
     "2.7 Quote in INR. Show GST separately."]])

DG_BIDS = {
    "DG-01_Bid_1_Shakti-Power-Gensets.pdf": ("Quotation - Shakti Power Gensets Pvt Ltd (synthetic)", [
        ["Ref: SPG/Q/2026/311   To: Tower B, Chennai (synthetic)   Package: DG-01",
         "GSTIN: 33XXXXX0000X1Z5 (synthetic placeholder)",
         "Email: sales@shakti-gensets.example   Address: SIDCO Industrial Estate, Ambattur, Chennai",
         "## Price",
         "Total price for 500 kVA diesel generator set as per Section 26 32 13: INR 48,50,000",
         "Price includes acoustic enclosure, 990 litre base fuel tank and AMF panel with 800 A ATS.",
         "Price is inclusive of freight up to site and unloading.",
         "Installation on your concrete pad with exhaust piping is included.",
         "Start-up, 4 hour load bank test and commissioning included.",
         "Factory acceptance test witnessed by client is included."],
        ["## Commercial terms",
         "This offer is valid for 90 days.",
         "Prices are firm till completion of supply.",
         "Delivery 10 weeks from receipt of purchase order.",
         "Warranty: 24 months from commissioning.",
         "Payment terms: 20% advance with PO, balance against delivery.",
         "GST @18% extra as applicable."]]),
    "DG-01_Bid_2_Deccan-DG-Systems.pdf": ("Offer - Deccan DG Systems (synthetic)", [
        ["Ref: DDS-2026-0788   Package: DG-01",
         "GSTIN: 36XXXXX0000X1Z2 (synthetic placeholder)",
         "Email: deccandg@gmail.com   Address: Plot 14, Phase II, IDA Cherlapally, Hyderabad",
         "## Price schedule",
         "Total price for 500 kVA diesel generator set with acoustic enclosure and 990 litre fuel tank: INR 44,20,000",
         "AMF panel with automatic transfer switch 800 A included."],
        ["## Terms and conditions",
         "Prices are ex-works our factory, Hyderabad.",
         "Transportation to site will be charged separately at Rs 85,000.",
         "Installation and exhaust piping are not in our scope; can be offered at Rs 1,60,000.",
         "Load bank test and commissioning are not in our scope; can be offered at Rs 75,000.",
         "Delivery 8 weeks from receipt of purchase order.",
         "Price valid for 45 days from date of quotation.",
         "Warranty: 12 months from commissioning.",
         "GST @18% extra as applicable."]]),
    "DG-01_Bid_3_Kaveri-Engineering-Works.pdf": ("Proposal - Kaveri Engineering Works (synthetic)", [
        ["Ref: KEW/DG/2026/45   Package: DG-01",
         "GSTIN: 29XXXXX0000X1Z8 (synthetic placeholder)",
         "Email: tenders@kaveri-eng.example   Address: Peenya Industrial Area, Bengaluru",
         "## Price",
         "Total lump sum price for 500 kVA DG set, FOR site Chennai, inclusive of freight, acoustic enclosure,",
         "990 litre fuel tank, AMF panel with ATS, installation, FAT, load bank test and commissioning:",
         "INR 47,90,000"],
        ["## Commercial",
         "Price valid for 30 days from date of quotation.",
         "Prices subject to variation for the engine as per the manufacturer's price list on date of dispatch.",
         "Delivery 14 weeks from receipt of purchase order.",
         "Warranty: 24 months from commissioning.",
         "Payment: 100% within 30 days of delivery.",
         "GST @18% extra as applicable."]]),
}

DG_REVISED = ("DG-01_Bid_2_Deccan-DG-Systems_REVISED.pdf", ("Offer - Deccan DG Systems (synthetic)", [
    ["REVISED OFFER   Ref: DDS-2026-0788 Rev 1   Package: DG-01   This revision supersedes our offer DDS-2026-0788.",
     "GSTIN: 36XXXXX0000X1Z2 (synthetic placeholder)",
     "## Price schedule",
     "Total price for 500 kVA diesel generator set, FOR site Chennai, inclusive of freight, enclosure, 990 litre fuel tank,",
     "AMF panel with ATS, installation, load bank test and commissioning: INR 46,40,000"],
    ["## Terms and conditions",
     "Delivery 8 weeks from receipt of purchase order.",
     "Price valid for 60 days from date of quotation.",
     "Warranty: 24 months from commissioning.",
     "GST @18% extra as applicable."]]))

DG_SUBMITTAL = ("DG-01_Submittal_Kaveri-Engineering-Works.pdf", ("Submittal 26 32 13-01 - Kaveri Engineering Works (synthetic)", [
    ["Product data - 500 kVA diesel generator set for DG-01",
     "Rated output: 500 kVA (400 kW) at 0.8 power factor, prime",
     "Output voltage: 415 V, 3 phase, 50 Hz",
     "Emissions: CPCB IV+ - type-approval certificate to follow",
     "Acoustic enclosure noise level: 78 dB(A) at 1 m",
     "Fuel tank: 990 litres base tank",
     "Alternator efficiency: 93.5 %",
     "AMF panel with ATS: 800 A, 4 pole"],
    ["Warranty: 24 months from commissioning",
     "Factory acceptance test: included, purchaser may witness",
     "Engine model and serial number: per final GA drawing"]]))


# ------------------------------------------------------------------------------------------------ TX-01 transformer
TX_SPEC = ("Section 26 12 19 - 11 kV Distribution Transformer 1000 kVA (sample spec)", [
    [f"Project: {PROJECT}   Package: TX-01   Enquiry ref: TB/ENQ/TX-01/2026",
     "## Part 1 - Technical requirements",
     "1.1 Rating: 1000 kVA, ONAN cooling, outdoor.",
     "1.2 Voltage ratio: 11 kV / 433 V, vector group Dyn11, 50 Hz.",
     "1.3 Impedance: 5 % (tolerance as per IS 2026).",
     "1.4 Total losses at 50 % load: maximum 3,600 W.",
     "1.5 Off-circuit tap changer: +/- 5 % in steps of 2.5 %.",
     "1.6 Windings: copper.",
     "1.7 Type tested to IS 1180 and IS 2026. Submit the short-circuit type-test report (CPRI or ERDA)."],
    ["## Part 2 - Commercial and scope requirements",
     "2.1 Warranty: minimum 36 months from commissioning.",
     "2.2 Delivery: FOR site Chennai. Freight and transit insurance in vendor scope.",
     "2.3 First filling of transformer oil to IS 335 in vendor scope.",
     "2.4 Routine tests at the factory, witnessed by the purchaser, in vendor scope.",
     "2.5 Site testing and commissioning in vendor scope.",
     "2.6 Required on site: 30 April 2027.",
     "2.7 Quote in INR. Show GST separately."]])

TX_BIDS = {
    "TX-01_Bid_1_Vindhya-Transformers.pdf": ("Quotation - Vindhya Transformers Ltd (synthetic)", [
        ["Ref: VTL/Q/26/1042   To: Tower B, Chennai (synthetic)   Package: TX-01",
         "GSTIN: 24XXXXX0000X1Z1 (synthetic placeholder)",
         "Email: sales@vindhya-tx.example   Address: GIDC Makarpura, Vadodara",
         "## Price",
         "Total price for 1000 kVA 11/0.433 kV transformer as per Section 26 12 19: INR 14,80,000",
         "Price is FOR site Chennai, inclusive of freight and transit insurance.",
         "First fill of transformer oil (IS 335) included.",
         "Routine tests at our works, witnessed by purchaser, included.",
         "Site testing and commissioning included."],
        ["## Commercial terms",
         "This offer is valid for 60 days.",
         "Prices subject to IEEMA price variation clause for copper, CRGO and oil.",
         "Delivery 8 weeks from receipt of approved drawings.",
         "Warranty: 36 months from commissioning.",
         "Payment terms: 10% advance with PO, balance against delivery.",
         "GST @18% extra as applicable."]]),
    "TX-01_Bid_2_Coromandel-Electricals.pdf": ("Offer - Coromandel Electricals (synthetic)", [
        ["Ref: CE/TX/2026/219   Package: TX-01",
         "GSTIN: 33XXXXX0000X2Z3 (synthetic placeholder)",
         "Email: coromandel.elec@yahoo.com   Address: SIPCOT Industrial Complex, Hosur",
         "## Price schedule",
         "Total price for 1000 kVA 11/0.433 kV transformer, aluminium windings: INR 13,60,000"],
        ["## Terms and conditions",
         "Prices are ex-works our factory, Hosur.",
         "Transportation to site will be charged separately at Rs 45,000.",
         "First filling of transformer oil is not included; can be offered at Rs 1,10,000.",
         "Site testing and commissioning are not in our scope; can be offered at Rs 35,000.",
         "Delivery 6 weeks from receipt of approved drawings.",
         "Price valid for 30 days from date of quotation.",
         "Warranty: 18 months from supply or 12 months from commissioning, whichever is earlier.",
         "GST @18% extra as applicable."]]),
    "TX-01_Bid_3_Narmada-Power-Equipment.pdf": ("Proposal - Narmada Power Equipment (synthetic)", [
        ["Ref: NPE/26/TX/88   Package: TX-01",
         "GSTIN: 27XXXXX0000X1Z9 (synthetic placeholder)",
         "Email: bids@narmada-power.example   Address: MIDC Chakan, Pune",
         "## Price",
         "Total lump sum price for 1000 kVA transformer, FOR site Chennai, inclusive of freight, transit insurance,",
         "first oil fill, witnessed routine tests, site testing and commissioning:",
         "INR 15,20,000"],
        ["## Commercial",
         "Price valid for 90 days from date of quotation.",
         "Prices are firm till completion of supply.",
         "Delivery 10 weeks from receipt of approved drawings.",
         "Warranty: 60 months from commissioning.",
         "Payment: 100% within 30 days of delivery.",
         "GST @18% extra as applicable."]]),
}

TX_SUBMITTAL = ("TX-01_Submittal_Vindhya-Transformers.pdf", ("Submittal 26 12 19-01 - Vindhya Transformers Ltd (synthetic)", [
    ["Product data - 1000 kVA distribution transformer for TX-01",
     "Rating: 1000 kVA, ONAN, outdoor",
     "Voltage ratio: 11 kV / 433 V, Dyn11, 50 Hz",
     "Impedance: 5 %",
     "Total losses at 50 % load: 3,750 W",
     "Off-circuit tap changer: +/- 5 % in steps of 2.5 %",
     "Windings: copper",
     "Short-circuit type-test report: CPRI report enclosed (synthetic reference CPRI/ST/0000)"],
    ["Warranty: 36 months from commissioning",
     "Routine tests: at our works, purchaser may witness",
     "Oil: first fill to IS 335 included"]]))


SCHEDULE = ("activity_id,activity_name,item_code,required_on_site,total_float_days\n"
            "B-2010,Commission DG set DG-01,DG-01,2027-06-15,12\n"
            "B-2020,Energise transformer TX-01,TX-01,2027-04-30,8\n")
LOG = ("item_code,item_name,package,vendor,po_date,quoted_lead_time_weeks,submittal_status,origin_country,origin_city,ship_mode,route\n"
       "DG-01,Diesel Generator 500kVA,DG-01,Kaveri Engineering Works (synthetic),2027-01-20,14,submitted,India,Bengaluru,road,"
       "Bengaluru>Site Chennai\n"
       "TX-01,Distribution Transformer 1000kVA,TX-01,Vindhya Transformers Ltd (synthetic),2027-01-10,8,submitted,India,Vadodara,road,"
       "Vadodara>Site Chennai\n")


def package(root: str, folder: str, spec_name: str, spec: tuple, bids: dict, revised: tuple, submittal: tuple) -> None:
    base = os.path.join(root, folder)
    names = ["1_SPEC", "2_BIDS", "3_SUBMITTAL"] + (["4_REVISED-BID (optional)"] if revised else [])
    parts = {k: os.path.join(base, k) for k in names}
    for p in parts.values():
        os.makedirs(p, exist_ok=True)
    pdf(os.path.join(parts["1_SPEC"], spec_name), *spec)
    for name, (title, pages) in bids.items():
        pdf(os.path.join(parts["2_BIDS"], name), title, pages)
    if revised:
        pdf(os.path.join(parts["4_REVISED-BID (optional)"], revised[0]), *revised[1])
    pdf(os.path.join(parts["3_SUBMITTAL"], submittal[0]), *submittal[1])


def main(out: str) -> None:
    setup = os.path.join(out, "0_PROJECT-SETUP")
    os.makedirs(setup, exist_ok=True)
    with open(os.path.join(setup, "schedule.csv"), "w", newline="") as f:
        f.write(SCHEDULE)
    with open(os.path.join(setup, "procurement_log.csv"), "w", newline="") as f:
        f.write(LOG)
    package(out, "DG-01_500kVA-Diesel-Generator", "DG-01_Spec_Section-26-32-13.pdf", DG_SPEC, DG_BIDS, DG_REVISED, DG_SUBMITTAL)
    package(out, "TX-01_1000kVA-Distribution-Transformer", "TX-01_Spec_Section-26-12-19.pdf", TX_SPEC, TX_BIDS, None, TX_SUBMITTAL)
    print("ok", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="india_samples")
    main(ap.parse_args().out)
