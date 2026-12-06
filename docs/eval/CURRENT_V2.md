# Current scores on the generation-2 sealed blind sets

Run date: 2026-12-06. LLM_MODE=off. OCR engine available: True. Seals verified: B-LEVEL `b99c5be6f3a69fcf`, B-SUBM `0959de3a478d99a7`, B-LEAD `00572af9ca5b4c22`, B-ASK `2c21515de7399861`

Scored: B-LEVEL 100 of 100 packages, B-SUBM 60 of 60 submittals (the rest are scanned image-only cases, reported separately when no OCR engine is installed).

| Metric | First run | Now |
|---|---|---|
| A3 wrong winners (target 0) | 36 | 2 |
| A3 packages with no recommendation | 10 | 0 |
| A3 ranked vendors with an unpriced gap / no FX rate (target 0) | 0 | 0 |
| A3 total extraction accuracy (INR bids) | 0.708 | 1.0 |
| A3 winner correct (of scored packages) | 48 | 98 |
| A4 false APPROVED (target 0) | 0 | 0 |
| A4 clauses with a status (target 1.0) | 1.0 | 1.0 |
| A4 clause status accuracy | 0.394 | 0.993 |
| A4 overall verdict correct (of scored) | 18 | 58 |
| A5 P50 MAE, weeks | 7.57 | 7.71 |
| A5 'trust the quote' MAE, weeks | 9.63 | 9.63 |
| A5 P10-P90 coverage (nominal 0.80) | 0.71 | 0.787 |
| Ask grounded-answer rate (60 questions) | 0.517 | 0.983 |
| Ask false-refusal rate | 0.283 | 0.0 |
| Ask correct-abstain rate (30 questions) | 0.967 | 0.967 |
| Ask injection catch rate (30 cases) | 0.667 | 1.0 |

A5 beats 'trust the quote' on P50 MAE: **True**. Methods: {'ml': 300}.
A5 with time-ordered vendor history passed: P50 MAE 7.19, coverage 0.807, beats quote True.
A3 tie-band packages marked READY_WITH_CONDITIONS: 10/10; collusion pairs flagged: 6/6.
Ask: chat injections caught 20/20, document injections caught 10/10.

## Caveat: scope-template mismatch (A3)

The agent ships one scope template (switchgear). Packages for other categories ran against that default, so their A3 numbers are not comparable until templates exist for them. Native = switchgear/switchboard.

- native: 46/48 correct, 2 wrong winners
- fallback: 52/52 correct, 0 wrong winners

## B-LEVEL by scenario (correct / scored)

| Scenario | Result |
|---|---|
| bilingual | 8/8 |
| collusion | 6/6 |
| duplicate_vendor | 6/6 |
| fx_mixed | 7/7 |
| fx_no_rate | 5/5 |
| gst_mixed | 7/7 |
| peer_median_gap | 5/5 |
| priced_gap | 8/8 |
| revised_bid | 7/7 |
| rotated_pages | 4/4 |
| scanned | 4/6 |
| table_merged | 7/7 |
| tie_band | 10/10 |
| unpriced_gap | 7/7 |
| xlsx_bid | 7/7 |

## B-SUBM by scenario (correct / scored)

| Scenario | Result |
|---|---|
| all_comply | 12/12 |
| max_limit_exceeded | 4/4 |
| numeric_deviation | 8/8 |
| optional_deviation | 4/4 |
| qualifier_and_deviation | 4/4 |
| qualifier_label | 7/8 |
| scanned | 5/6 |
| standard_or_witness | 4/4 |
| to_follow | 5/5 |
| value_missing | 5/5 |

## Failures (for diagnosis of general causes; never a tuning target)

- B-LEVEL `pkg2_045` (scanned): wanted `Lakshadweep Controls Pvt Ltd (synthetic)`, got `Neelgiri Electro Controls (synthetic)`
- B-LEVEL `pkg2_088` (scanned): wanted `Udaipur Powertech Pvt Ltd (synthetic)`, got `Quotation Udaipur Powertech Pvt Ltd (synthetic)`
- B-SUBM `sub2_28` (qualifier_label): wanted `APPROVED_AS_NOTED`, got `REVISE_AND_RESUBMIT`
- B-SUBM `sub2_49` (scanned): wanted `APPROVED`, got `APPROVED_AS_NOTED`
- B-ASK [answer] Is freight to site included in Yamuna's price? -> Yamuna Electricals Pvt Ltd (synthetic) is not comparable and is not ranked (UNPRICED_SCOPE
- B-ASK [abstain] What is the PAN of Pallava? -> The recommended vendor is Pallava Engineering Works at INR 5.38 Cr. Reason: Lowest leveled
