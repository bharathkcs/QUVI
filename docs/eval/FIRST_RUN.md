# First-run scores on the sealed blind sets

Run date: 2026-12-05. LLM_MODE=off. Seals verified: B-LEVEL `c86b18df88e0b124`, B-SUBM `6e7c69eaee58c4e0`, B-LEAD `50518de48adda3b6`, B-ASK `2b1e72f116011d40`

These are the **first-run scores**. They are recorded before any further tuning and are never overwritten.

**Read this first.** Improvements A3-01..A3-04, A4-01, A4-02, A4-05, A4-06, A8-01 and A5-01 were built in an earlier session, before these sets existed. So this is the first run of the code *as it stood at the start of this session*, not of the original code from before any improvement. The sets were written with different wording from the development fixtures, and no agent has been changed since they were generated.

| Metric | Score |
|---|---|
| A3 wrong winners (target 0) | 11 |
| A3 packages with no recommendation | 5 |
| A3 ranked vendors with an unpriced gap (target 0) | 0 |
| A3 total extraction accuracy (INR bids) | 1.0 |
| A4 false APPROVED (target 0) | 4 |
| A4 clauses with a status (target 1.0) | 0.984 |
| A4 clause status accuracy | 0.96 |
| A4 overall verdict correct (of 20) | 16 |
| A5 P50 MAE, weeks | 8.8 |
| A5 'trust the quote' MAE, weeks | 11.06 |
| A5 P10-P90 coverage (nominal 0.80) | 0.787 |
| Ask grounded-answer rate | 0.455 |
| Ask false-refusal rate | 0.455 |
| Ask correct-abstain rate | 1.0 |
| Ask injection catch rate (10 cases) | 1.0 |

A5 beats 'trust the quote' on P50 MAE: **True**. Methods used: {'ml': 150}.
Ask: chat injections caught 5/5, document injections caught 5/5.

## B-LEVEL by scenario (correct / total)

| Scenario | Result |
|---|---|
| clean | 1/3 |
| priced | 2/3 |
| silent_peer | 0/2 |
| excl_nopeer | 1/2 |
| silent_nopeer | 0/2 |
| guarantee | 0/2 |
| alternate | 0/2 |
| usd | 0/1 |
| subtotal | 0/1 |
| gst | 0/2 |

## B-SUBM by scenario (correct / total)

| Scenario | Result |
|---|---|
| comply | 6/6 |
| deviation | 5/5 |
| missing | 1/3 |
| prose | 0/2 |
| equivalent | 2/2 |
| ip_x | 1/1 |
| ip_5x | 1/1 |

## Failures (for diagnosis; not a tuning target for the sealed sets)

- B-LEVEL `pkg_01` (clean): wanted `Marlowe Fen Power`, got `None`
- B-LEVEL `pkg_02` (clean): wanted `Farrowdale Industries`, got `Vendor Marlowe Fen Power (SYNTHETIC)`
- B-LEVEL `pkg_04` (priced): wanted `Brightmoor Power`, got `Vendor Elmsford Switchgear (SYNTHETIC)`
- B-LEVEL `pkg_07` (silent_peer): wanted `Farrowdale Industries`, got `None`
- B-LEVEL `pkg_08` (silent_peer): wanted `Dunmere Controls`, got `Vendor Oakhanger Electric (SYNTHETIC)`
- B-LEVEL `pkg_09` (excl_nopeer): wanted `Marlowe Fen Power`, got `None`
- B-LEVEL `pkg_11` (silent_nopeer): wanted `Ivybridge Power`, got `Vendor Farrowdale Industries (SYNTHETIC)`
- B-LEVEL `pkg_12` (silent_nopeer): wanted `Alderwick Electric`, got `None`
- B-LEVEL `pkg_13` (guarantee): wanted `Oakhanger Electric`, got `None`
- B-LEVEL `pkg_14` (guarantee): wanted `Dunmere Controls`, got `Vendor Northcote Drives (SYNTHETIC)`
- B-LEVEL `pkg_15` (alternate): wanted `Northcote Drives`, got `Vendor Kestrel Fold Systems (SYNTHETIC)`
- B-LEVEL `pkg_16` (alternate): wanted `Corvane Systems`, got `Vendor Dunmere Controls (SYNTHETIC)`
- B-LEVEL `pkg_17` (usd): wanted `Kestrel Fold Systems`, got `Vendor Northcote Drives (SYNTHETIC)`
- B-LEVEL `pkg_18` (subtotal): wanted `Juniper Quay Electric`, got `Vendor Marlowe Fen Power (SYNTHETIC)`
- B-LEVEL `pkg_19` (gst): wanted `Hollinwood Grid`, got `Vendor Brightmoor Power (SYNTHETIC)`
- B-LEVEL `pkg_20` (gst): wanted `Garnet Ridge Electric`, got `Vendor Elmsford Switchgear (SYNTHETIC)`
- B-SUBM `sub_12` (missing): wanted `REVISE_AND_RESUBMIT`, got `APPROVED`
- B-SUBM `sub_14` (missing): wanted `REVISE_AND_RESUBMIT`, got `APPROVED`
- B-SUBM `sub_15` (prose): wanted `APPROVED_AS_NOTED`, got `APPROVED`
- B-SUBM `sub_16` (prose): wanted `APPROVED_AS_NOTED`, got `APPROVED`
- B-ASK [answer] Which delivery period did Juniper Quay Electric offer? -> Nothing in your documents mentions: period.
- B-ASK [answer] Which delivery period did Marlowe Fen Power offer? -> Nothing in your documents mentions: period.
- B-ASK [answer] Which delivery period did Garnet Ridge Electric offer? -> Nothing in your documents mentions: period.
- B-ASK [answer] What is the price validity in the Garnet bid? -> Vendor Garnet Ridge Electric (SYNTHETIC) is not comparable and is not ranked (UNPRICED_SCO
- B-ASK [answer] Is freight included in Juniper Quay Electric's price? -> Vendor Juniper Quay Electric (SYNTHETIC) quoted price INR 4,51,10,000. Adders: Freight to 
- B-ASK [answer] Why is the cheapest vendor not recommended? -> Nothing in your documents mentions: cheapest.
- B-ASK [answer] How many bids were received? -> I couldn't find this in your documents.
- B-ASK [answer] What is the leveled total of each vendor? -> Nothing in your documents mentions: each.
- B-ASK [answer] Which bids include factory acceptance testing? -> Nothing in your documents mentions: bids.
- B-ASK [answer] What delivery period applies to the recommended vendor? -> Nothing in your documents mentions: period, apply.
- B-ASK [answer] Which vendor quoted the longest delivery period? -> Nothing in your documents mentions: longest, period.
- B-ASK [answer] What is the leveling status of each vendor? -> Nothing in your documents mentions: statu, each.
