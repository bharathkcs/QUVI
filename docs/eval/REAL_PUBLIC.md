# Bid leveling on real public documents (2026-12-07)

8 real quotes (public records; files not in the repo, matched by SHA-256). Ground truth: `eval/real_public/expected.yaml`, written by hand. Runner: `scripts/eval_real_public.py`.
Rules always run. The LLM and Final columns (model reading; model merged with rules, rules kept on a disagreement) are filled only by `--llm` with a model (`make local-ai`, or the cloud key); otherwise they say not run and Final = rules.

| Field | Rules correct | Accuracy | Precision | Recall | LLM | Final |
|---|---|---|---|---|---|---|
| supplier | 8/8 | 100% | 100% | 100% | not run | = rules |
| total | 8/8 | 100% | 100% | 100% | not run | = rules |
| currency | 8/8 | 100% | 100% | 100% | not run | = rules |
| currency_assumed | 8/8 | 100% | 100% | 100% | not run | = rules |
| validity_days | 8/8 | 100% | 100% | 100% | not run | = rules |
| validity_conflict | 8/8 | 100% | 100% | 100% | not run | = rules |
| delivery_weeks | 8/8 | 100% | 100% | 100% | not run | = rules |
| delivery_multiple | 8/8 | 100% | 100% | 100% | not run | = rules |
| warranty_months | 8/8 | 100% | 100% | 100% | not run | = rules |
| freight | 8/8 | 100% | 100% | 100% | not run | = rules |
| taxes_excluded | 8/8 | 100% | 100% | 100% | not run | = rules |
| rating | 8/8 | 100% | 100% | 100% | not run | = rules |
| garbled | 8/8 | 100% | 100% | 100% | not run | = rules |

Seconds per bid (parse + read): median 0.3, max 22.3; LLM_MODE=off.

All fields: 104/104 (100%).

## Misses

| Doc | Field | Expected | Rules read |
|---|---|---|---|

## Notes

- **Development set, not a held-out score.** These 8 quotes were read while the Step 4 rules were written (delivery / validity / warranty phrases, sign-off supplier, exclusions lists, table borders, shifted fonts), so the score above is optimistic for unseen documents. Rules accuracy on the same 104 values before the Step 4 fixes (measured 2026-12-07): 57/104 (55%).
- Ground truth was corrected once after a second reading, before any fix: file 05 does state a warranty ('Warranty - 5 year CPG warranty'), first written down as not stated.
- Files 09-16 of the public set are bid tabulations, comparisons, specs and notes, not quotes; they are not scored here.
- **Submittal check on a real pair (file 12 spec vs file 03 quote): not usable yet.** The rules found 0 checkable requirements in file 12, because its requirements are a numbered fill-in form ('1. Kohler 300REOZJ, 300kW, 277/480', with blank answer lines between items) and not 'x.y' clause codes. The result was 'insufficient data', confidence 0, handed to a person. The LLM requirement reader was not run (`LLM_MODE=off`). The pair also differs on purpose (a 300 kW spec against a 40 kW quote), so a correct check must show the rating as a deviation.

Precision = share of values the rules gave that are right; recall = share of stated facts the rules found. Not scored: exclusions other than taxes and freight (listed in expected.yaml).
