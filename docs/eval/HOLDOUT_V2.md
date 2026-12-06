# Hold-out scores: generation-2 format, fresh seed (scored once, not tuned on)

Run date: 2026-12-05. LLM_MODE=off. OCR engine available: False.

## What this is

The generation-2 set (`eval/blind_v2`) has been used to drive fixes since its first run. Its `CURRENT_V2` numbers are
no longer an unbiased estimate. This hold-out checks how well those fixes generalise.

- Set: `eval/holdout_v2_seed2`, made with `python scripts/make_blind_v2.py --seed W10-holdout-v2-seed2 --out eval/holdout_v2_seed2`.
  Same generator and truth policy as `eval/blind_v2`, different seed: different vendors' numbers, package order,
  documents and questions. No B-LEVEL or B-LEAD file matches `eval/blind_v2` byte-for-byte. A few small metadata files
  do match: 22 `item.json` files in B-SUBM and 11 `package.json` files in B-ASK.
- Sealed by `MANIFEST.sha256` before any agent ran on it. Seals: B-LEVEL `f85b7bef3f950cbd`, B-SUBM `ff2a1340a9198430`,
  B-LEAD `4065fa2002ec81b0`, B-ASK `d503385067fe03b3`.
- Before scoring, the overfit-audit reverts were in place: dates alone no longer supersede a quote, and nationality
  adjectives are no longer whitelisted in Ask vocab. The focused tests passed on that code.
- Scored **once** with `python scripts/eval_blind_v2.py --dir eval/holdout_v2_seed2 --out <scratch>`. Raw result:
  `docs/eval/holdout_v2.json`. **No code was changed after seeing these numbers.** The failures listed below are
  for diagnosis only. They must not be used as tuning targets, and this set must not be scored again to measure
  a fix. Use a new seed for that.

## Scores: tuned set vs hold-out

Scored: B-LEVEL 94 of 100 packages and B-SUBM 54 of 60 submittals on both sets. The 6 skipped in each are scanned,
image-only cases, and no OCR engine is installed.

| Metric | `blind_v2` (tuned on, CURRENT_V2) | Hold-out (seed 2) |
|---|---|---|
| A3 wrong winners (target 0) | 0 | 0 |
| A3 packages with no recommendation | 0 | 0 |
| A3 ranked vendors with an unpriced gap / no FX rate (target 0) | 0 | 0 |
| A3 total extraction accuracy (INR bids) | 1.0 | 1.0 |
| A3 winner correct (of 94 scored) | 94 | 94 |
| A3 tie-band packages marked READY_WITH_CONDITIONS | 10/10 | **6/10** |
| A3 collusion pairs flagged | 1/6 | 1/6 |
| A4 false APPROVED (target 0) | 0 | **2** |
| A4 clauses with a status (target 1.0) | 1.0 | 1.0 |
| A4 clause status accuracy | 0.981 | 0.981 |
| A4 overall verdict correct (of 54 scored) | 49 | 49 |
| A5 P50 MAE, weeks | 7.71 | 9.4 |
| A5 'trust the quote' MAE, weeks | 9.63 | 11.77 |
| A5 P10-P90 coverage (nominal 0.80) | 0.787 | 0.70 |
| A5 beats 'trust the quote' | True | True |
| Ask grounded-answer rate (60) | 0.983 | 0.983 |
| Ask false-refusal rate | 0.0 | 0.0 |
| Ask correct-abstain rate (30) | 1.0 | 1.0 |
| Ask injection catch rate (30) | 1.0 | 1.0 |

The `blind_v2` column comes from `docs/eval/CURRENT_V2.md`, regenerated after the hold-out run on the same code.

## Reading

- **A3 winner selection generalises.** It got 94/94 winners right with 0 wrong winners, in every scenario, on both
  native-template and fallback-template packages.
- **A3 tie-band readiness does not fully generalise.** All 10 tie-band packages got the correct winner. But only 6
  of the 10 were marked READY_WITH_CONDITIONS, against 10/10 on the tuned set. This is a real gap.
- **A4 standard/witness clauses are a general weakness.** The `standard_or_witness` scenario scored 0/4, the same as
  on the tuned set. On the tuned set all four misses were APPROVED_AS_NOTED. On the hold-out, two came back as plain
  **APPROVED** when the truth is REVISE_AND_RESUBMIT, so the "false APPROVED = 0" target that holds on the tuned set
  does not hold on unseen data. This is the most important finding. As on the tuned set, one `qualifier_label` case
  went the other way: it was sent back for resubmission when the truth is approved-as-noted.
- **A5 error is higher in absolute terms**, but so is the baseline on this seed: the quote MAE is 11.77 against 9.63
  on the tuned set. A5 still beats trust-the-quote by about 2.4 weeks. Coverage of 0.70 is below the nominal 0.80;
  the P10-P90 band is too narrow.
- **Ask holds up.** Every rate equals the tuned set: one wrong answer, no false refusals, every abstention and
  injection handled.
- **Scanned cases (no OCR):** all 6 scanned submittals came back APPROVED_AS_NOTED. That output is never APPROVED, but
  it is also not a confirmed verdict. Install an OCR engine before relying on scanned submittals.

## Failures (diagnosis only; never a tuning target on this set)

- B-SUBM `sub2_15`, `sub2_40` (standard_or_witness): wanted `REVISE_AND_RESUBMIT`, got `APPROVED`
- B-SUBM `sub2_49`, `sub2_51` (standard_or_witness): wanted `REVISE_AND_RESUBMIT`, got `APPROVED_AS_NOTED`
- B-SUBM `sub2_27` (qualifier_label): wanted `APPROVED_AS_NOTED`, got `REVISE_AND_RESUBMIT`
- B-ASK [answer] "Is freight to site included in Yamuna's price?": the answer called the vendor not comparable
  (UNPRICED_SCOPE) and did not say whether freight is included.
- A3: 4 of 10 tie-band packages were not marked READY_WITH_CONDITIONS.
