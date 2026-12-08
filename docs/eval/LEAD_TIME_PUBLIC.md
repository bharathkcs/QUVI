# Lead time from public quotes: ranges and calibration (2026-12-07)

Data: `datasets/lead_times_public.csv`. There are 15 lead-time statements read from 6 public bid documents (2021-2026).
Each statement has its URL, page, line and printed words. Code: `backend/app/agents/a5_lead_time/public_quotes.py`.
Each point is the midpoint of the quoted range, in weeks.

| Family | Points (N) | P10 | P50 | P90 (weeks) | Dated | Used by Lead time? |
|---|---|---|---|---|---|---|
| Generator | 10 | 13.0 | 19.0 | 28.2 | 2021-01-14 to 2025-11-19 | yes (N ≥ 8): shown as "based on 10 public quotes" |
| Transformer | 4 | 9.5 | 29.0 | 29.0 | 2025-04-23 to 2026-02-12 | no: shown for reference; confidence × 0.85 with a warning |
| Transfer switch | 1 | 15.0 | 15.0 | 15.0 | 2025-11-19 | no: same |

## Calibration

- **Against real deliveries: not measured.** None of the public documents records when the equipment actually arrived,
  so there is no ground truth for whether a P10-P90 range covers real outcomes.
- **Leave-one-out check (generators):** a range built from the other 9 points contains the left-out point 9 times out of
  10. This shows only that quotes agree with each other. It is not a delivery calibration. Transformer (N = 4) is too
  small for this check to mean anything.
- **The ranges mix different things.** They mix sizes (25-450 kW), fuels, years (2021-2026), regions (US only) and bases
  ("from order date", "ARO", "after written release", "in stock"). They describe what suppliers quoted, not what was
  delivered.

## What is needed for the plan's "≥ 20 cited data points"

- **Generators:** 10 points. **Transformers:** 4 points.
- More points need more public bid tabs and quotes, which means downloading them (outbound, needs owner approval). The
  plan suggests the Dover DE transformer bid tabs.
- Each new row must carry its URL, page, line and printed words. The test in
  `backend/tests/test_step9_public_lead_times.py` checks that the printed words contain the numbers.
