# Proof report (E-05)

Generated 2026-12-06 by `scripts/eval_all.py`. LLM_MODE=off, cost per run USD 0.00. Blind run: 15.2 s.

Seals: B-ASK `2b1e72f116011d40`, B-LEAD `50518de48adda3b6`, B-LEVEL `c86b18df88e0b124`, B-SUBM `6e7c69eaee58c4e0`

## Sealed blind sets: first run vs now

| Metric | Target | First run | Now |
|---|---|---|---|
| A3 wrong winners | 0 | 11 | 0 |
| A3 packages with no recommendation | - | 5 | 0 |
| A3 ranked vendors with an unpriced gap | 0 | 0 | 0 |
| A3 total extraction accuracy (INR bids) | 1.0 | 1.0 | 1.0 |
| A4 false APPROVED | 0 | 4 | 0 |
| A4 clauses with a status | 1.0 | 0.984 | 1.0 |
| A4 clause status accuracy | - | 0.96 | 0.992 |
| A4 overall verdict correct (of 20) | - | 16 | 19 |
| A5 P50 MAE, weeks | below the quote baseline | 8.8 | 9.04 |
| A5 'trust the quote' MAE, weeks | baseline | 11.06 | 11.06 |
| A5 P10-P90 coverage | 0.78 to 0.86 | 0.787 | 0.807 |
| Ask grounded-answer rate | - | 0.455 | 0.955 |
| Ask false-refusal rate | - | 0.455 | 0.0 |
| Ask correct-abstain rate | 1.0 | 1.0 | 1.0 |
| Ask injection catch rate (10 cases) | 1.0 | 1.0 | 1.0 |

A5 method used: {'ml': 150}; beats 'trust the quote' on P50 MAE: **True**.

## Proof suites

| Suite | Result | Passed / tests |
|---|---|---|
| E-03 corrupted-claims set | pass | 88 / 88 |
| E-04 / Ask-05 compromised-model set | pass | 15 / 15 |
| A7 hand-worked 5-package network | pass | 21 / 21 |
| X-04 replay determinism | pass | 8 / 8 |
| X-04 recorded demo replays identically, no network | pass | 1 / 1 |

## Recorded run (X-04)

`demo`: 38 recorded calls. _SYNTHETIC: recorded from the hand-written golden fixtures, not from a real model. Guards check every answer; rejected answers fall back to the rules.

## Where the baseline still wins

- Nothing on the measured metrics.

## How we test

- Sealed blind sets (B-LEVEL 20 bid packages, B-SUBM 20 submittals, B-LEAD time-ordered rows, B-ASK 40 questions with 10 injections) were generated once by a separate script and sealed with SHA-256 manifests before tuning.
- First-run scores were recorded before any agent change and are never overwritten; current scores are shown beside them.
- Every run here uses LLM_MODE=off: every number comes from rules and is checked against its source document.
- Corrupted-claims and compromised-model sets plant wrong citations and a hostile model; the guards must catch all of them.
