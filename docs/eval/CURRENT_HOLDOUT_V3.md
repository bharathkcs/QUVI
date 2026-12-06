# Current scores on the generation-3 sealed sets (HOLDOUT_V3)

Run date: 2026-12-06. LLM_MODE=off. OCR engine available: True. Seals verified: B-LEVEL `50672d56f16f308a`, B-SUBM `29cb30dec6f90ecc`, B-LEAD `15a39704f8adacb6`

Scored: B-LEVEL 96 of 96 packages, B-SUBM 52 of 52 submittals (the rest are scanned image-only cases when no OCR engine is available).

| Metric | Score |
|---|---|
| Bid leveling wrong winners (target 0) | 1 |
| Bid leveling packages with no recommendation | 0 |
| Bid leveling ranked vendors with an unpriced gap / no FX rate (target 0) | 0 |
| Bid leveling total extraction accuracy (INR bids) | 1.0 |
| Bid leveling winner correct (of scored packages) | 95 |
| Bid leveling tie-band packages READY_WITH_CONDITIONS | 10/10 |
| Bid leveling collusion pairs flagged | 4/4 |
| Submittal check false APPROVED (target 0) | 1 |
| Submittal check clauses with a status (target 1.0) | 1.0 |
| Submittal check clause status accuracy | 0.986 |
| Submittal check overall verdict correct (of scored) | 48 |
| Submittal check scanned submittals with a typed 'could not read page' result | 5/5 |
| Lead time P50 MAE, weeks | 9.95 |
| Lead time 'trust the quote' MAE, weeks | 11.19 |
| Lead time P10-P90 coverage (nominal 0.80) | 0.717 |

Lead time beats 'trust the quote' on P50 MAE: **True**. Methods: {'quote_only': 196, 'ml': 104}.
Lead time with time-ordered vendor history: P50 MAE 9.53, coverage 0.747, beats quote True.

Scope template: native 9/9 correct, fallback 86/87 correct.

## B-LEVEL by scenario (correct / scored)

| Scenario | Result |
|---|---|
| collusion | 4/4 |
| duplicate_vendor | 5/5 |
| fx_mixed | 6/6 |
| fx_no_rate | 4/4 |
| gst_mixed | 6/6 |
| letter | 6/6 |
| multilingual | 8/8 |
| peer_median_gap | 4/4 |
| priced_gap | 6/6 |
| revised_bid | 6/6 |
| rotated | 4/4 |
| scanned_skew | 4/5 |
| summary_box | 6/6 |
| tie_band | 10/10 |
| two_part | 5/5 |
| unpriced_gap | 5/5 |
| xlsx_multi | 6/6 |

## B-SUBM by scenario (correct / scored)

| Scenario | Result |
|---|---|
| all_comply | 6/8 |
| max_limit_exceeded | 3/3 |
| numeric_deviation | 6/6 |
| optional_deviation | 3/3 |
| qualifier_label | 4/5 |
| scanned | 4/5 |
| standard_blanket | 4/4 |
| standard_older | 3/3 |
| standard_silent | 2/2 |
| to_follow | 3/3 |
| value_missing | 4/4 |
| witness_refused | 2/2 |
| witness_silent | 4/4 |

Per-case expected values are intentionally not printed (sealed set; failures guide general fixes only).
