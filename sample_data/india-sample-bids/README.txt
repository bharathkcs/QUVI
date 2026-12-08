QUVI - INDIA TEST SET (synthetic)
=================================
Two packages for one project, "Tower B, Chennai". Everything is in INR. All companies are fictional and marked
"(synthetic)". GST numbers use the placeholder XXXXX0000X, so they never match a real business.

FOLDERS
-------
0_PROJECT-SETUP
    schedule.csv          when each item is needed on site (DG-01: 15 Jun 2027, TX-01: 30 Apr 2027)
    procurement_log.csv   the two items, supplier, PO date, lead time, factory city

DG-01_500kVA-Diesel-Generator
    1_SPEC                the specification (Section 26 32 13): 500 kVA, CPCB IV+, 75 dB(A), 990 L tank, ATS ...
    2_BIDS                three competing quotes for the SAME generator
                          1 Shakti Power Gensets    INR 48,50,000  everything included, 90-day validity
                          2 Deccan DG Systems       INR 44,20,000  ex-works: freight, installation and load bank
                                                    extra (Rs 85,000 + 1,60,000 + 75,000); warranty only 12 months
                          3 Kaveri Engineering      INR 47,90,000  everything included, but only 30-day validity
                                                    and a price-variation clause
    3_SUBMITTAL           Kaveri's product data (has deliberate problems: 78 dB(A), 93.5 % efficiency,
                          CPCB certificate "to follow")
    4_REVISED-BID         optional: Deccan's revised offer (INR 46,40,000, everything included)

TX-01_1000kVA-Distribution-Transformer
    1_SPEC                the specification (Section 26 12 19): 1000 kVA, 11/0.433 kV, Dyn11, losses, copper ...
    2_BIDS                three competing quotes for the SAME transformer
                          1 Vindhya Transformers    INR 14,80,000  everything included, IEEMA price variation
                          2 Coromandel Electricals  INR 13,60,000  ex-works: freight, oil, commissioning extra;
                                                    aluminium windings (spec asks copper); factory tests not mentioned
                          3 Narmada Power Equipment INR 15,20,000  everything included, firm price, 60-month warranty
    3_SUBMITTAL           Vindhya's product data (losses 3,750 W against a 3,600 W limit)

HOW TO TEST (about 10 minutes)
------------------------------
1. New project: name "Tower B", Site city "Chennai", Site country "India" (currency becomes INR).
2. Upload files step: add both CSVs from 0_PROJECT-SETUP and both spec PDFs (1_SPEC of each package).
   Confirm the proposed packages, or create packages DG-01 and TX-01 yourself.
3. Open package DG-01 > Bids & suppliers > upload the three PDFs from 2_BIDS (supplier names fill in by themselves).
   Use "Open early" (or wait for the deadline) to open and compare.
4. Do the same for TX-01.
5. Equipment tracker > DG-01 > Documents: upload the file in 3_SUBMITTAL. Same for TX-01.
6. Optional: on DG-01 upload the file in 4_REVISED-BID as a revised bid from Deccan and compare again.

WHAT YOU SHOULD SEE (checked with the AI switched off; with the AI on the wording is richer)
--------------------------------------------------------------------------------------------
DG-01  Compare: all three bids comparable.
       Deccan is cheapest after adding its extras: 44.20 + 0.85 + 1.60 + 0.75 = INR 47.40 lakh,
       then Kaveri 47.90 lakh, then Shakti 48.50 lakh.
       QUVI recommends Deccan WITH CONDITIONS: its warranty (12 months) is below the 24-month spec.
       Questions tab: asks Kaveri to label its total price.
       Submittal: revise and resubmit (noise level and efficiency deviate; CPCB certificate missing).
       After the revised Deccan bid (46.40 lakh, all included, 24-month warranty) Deccan is cheapest at 46.40 lakh
       and the warranty condition goes away.
TX-01  Compare: Vindhya 14.80 lakh and Narmada 15.20 lakh comparable; Coromandel held back because its
       factory / routine tests are not mentioned (QUVI drafts the question to ask).
       QUVI recommends Vindhya (lowest at 14.80 lakh); its terms show the IEEMA price-variation clause to note.
       Submittal: revise and resubmit (losses 3,750 W above the 3,600 W limit).
Supplier checks: GST, bank-letter and court checks show "not checked" because these are fictional companies;
that is expected for test data.

To rebuild this folder: python scripts/make_india_samples.py --out "<this folder>" (in the QUVI code).
