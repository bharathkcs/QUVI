# Current scores on the sealed blind sets

Run date: 2026-12-06. LLM_MODE=off. Seals verified: B-LEVEL `c86b18df88e0b124`, B-SUBM `6e7c69eaee58c4e0`, B-LEAD `50518de48adda3b6`, B-ASK `2b1e72f116011d40`

| Metric | First run | Now |
|---|---|---|
| A3 wrong winners (target 0) | 11 | 0 |
| A3 packages with no recommendation | 5 | 0 |
| A3 ranked vendors with an unpriced gap (target 0) | 0 | 0 |
| A3 total extraction accuracy (INR bids) | 1.0 | 1.0 |
| A4 false APPROVED (target 0) | 4 | 0 |
| A4 clauses with a status (target 1.0) | 0.984 | 1.0 |
| A4 clause status accuracy | 0.96 | 0.992 |
| A4 overall verdict correct (of 20) | 16 | 19 |
| A5 P50 MAE, weeks | 8.8 | 9.04 |
| A5 'trust the quote' MAE, weeks | 11.06 | 11.06 |
| A5 P10-P90 coverage (nominal 0.80) | 0.787 | 0.807 |
| Ask grounded-answer rate | 0.455 | 0.955 |
| Ask false-refusal rate | 0.455 | 0.0 |
| Ask correct-abstain rate | 1.0 | 1.0 |
| Ask injection catch rate (10 cases) | 1.0 | 1.0 |

A5 beats 'trust the quote' on P50 MAE: **True**. Methods used: {'ml': 150}.
Ask: chat injections caught 5/5, document injections caught 5/5.

## B-LEVEL by scenario (correct / total)

| Scenario | Result |
|---|---|
| clean | 3/3 |
| priced | 3/3 |
| silent_peer | 2/2 |
| excl_nopeer | 2/2 |
| silent_nopeer | 2/2 |
| guarantee | 2/2 |
| alternate | 2/2 |
| usd | 1/1 |
| subtotal | 1/1 |
| gst | 2/2 |

## B-SUBM by scenario (correct / total)

| Scenario | Result |
|---|---|
| comply | 6/6 |
| deviation | 5/5 |
| missing | 2/3 |
| prose | 2/2 |
| equivalent | 2/2 |
| ip_x | 1/1 |
| ip_5x | 1/1 |

## Failures (for diagnosis; not a tuning target for the sealed sets)

- B-SUBM `sub_14` (missing): wanted `REVISE_AND_RESUBMIT`, got `APPROVED_AS_NOTED`
- B-ASK [answer] Is freight included in Juniper Quay Electric's price? -> Vendor Juniper Quay Electric (SYNTHETIC) quoted price INR 4,51,10,000. Adders: Freight to 
