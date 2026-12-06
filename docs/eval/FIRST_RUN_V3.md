# First-run scores on the generation-3 sealed sets (V3)

Run date: 2026-12-06. LLM_MODE=off. OCR engine available: False. Seals verified: B-LEVEL `7b16d26da34c440d`, B-SUBM `e4b0154ba35f2770`, B-LEAD `b9c9fc04d16478c7`

Scored: B-LEVEL 91 of 96 packages, B-SUBM 47 of 52 submittals (the rest are scanned image-only cases when no OCR engine is available).

| Metric | Score |
|---|---|
| Bid leveling wrong winners (target 0) | 50 |
| Bid leveling packages with no recommendation | 41 |
| Bid leveling ranked vendors with an unpriced gap / no FX rate (target 0) | 0 |
| Bid leveling total extraction accuracy (INR bids) | 0.0 |
| Bid leveling winner correct (of scored packages) | 0 |
| Bid leveling tie-band packages READY_WITH_CONDITIONS | 2/10 |
| Bid leveling collusion pairs flagged | 0/4 |
| Submittal check false APPROVED (target 0) | 0 |
| Submittal check clauses with a status (target 1.0) | 1.0 |
| Submittal check clause status accuracy | 0.559 |
| Submittal check overall verdict correct (of scored) | 28 |
| Submittal check scanned submittals with a typed 'could not read page' result | n/a |
| Lead time P50 MAE, weeks | 8.27 |
| Lead time 'trust the quote' MAE, weeks | 9.45 |
| Lead time P10-P90 coverage (nominal 0.80) | 0.597 |

Lead time beats 'trust the quote' on P50 MAE: **True**. Methods: {'ml': 90, 'quote_only': 210}.
Lead time with time-ordered vendor history: P50 MAE 8.19, coverage 0.6, beats quote True.

Scope template: native 0/8 correct, fallback 0/83 correct.

## B-LEVEL by scenario (correct / scored)

| Scenario | Result |
|---|---|
| collusion | 0/4 |
| duplicate_vendor | 0/5 |
| fx_mixed | 0/6 |
| fx_no_rate | 0/4 |
| gst_mixed | 0/6 |
| letter | 0/6 |
| multilingual | 0/8 |
| peer_median_gap | 0/4 |
| priced_gap | 0/6 |
| revised_bid | 0/6 |
| rotated | 0/4 |
| summary_box | 0/6 |
| tie_band | 0/10 |
| two_part | 0/5 |
| unpriced_gap | 0/5 |
| xlsx_multi | 0/6 |

## B-SUBM by scenario (correct / scored)

| Scenario | Result |
|---|---|
| all_comply | 0/8 |
| max_limit_exceeded | 3/3 |
| numeric_deviation | 5/6 |
| optional_deviation | 0/3 |
| qualifier_label | 0/5 |
| standard_blanket | 4/4 |
| standard_older | 2/3 |
| standard_silent | 2/2 |
| to_follow | 2/3 |
| value_missing | 4/4 |
| witness_refused | 2/2 |
| witness_silent | 4/4 |

Per-case expected values are intentionally not printed (sealed set; failures guide general fixes only).
