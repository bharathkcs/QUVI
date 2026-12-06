# Hand-worked 5-package network (A7-03 acceptance, synthetic)

Day 0 = 2027-01-04. Each package has a planned arrival on site (`procure_days`) and an installation duration
(`install_days`). A package's installation starts at
`ES = max(arrival, max over predecessors (EF_pred + lag))` and `EF = ES + install_days` (finish-to-start links).

## CPM (planned arrivals)

| Pkg | arrival | ES | EF | LF | LS | total float |
|---|---|---|---|---|---|---|
| A | 100 | 100 | 120 | 120 (E.LS − 0) | 100 | 0 |
| B | 60 | 60 | 90 | 110 (E.LS − 10) | 80 | 20 |
| C | 30 | 30 | 40 | 75 (D.LS − 5) | 65 | 35 |
| D | 50 | max(50, 40+5) = 50 | 90 | 120 (E.LS − 0) | 80 | 30 |
| E | 70 | max(70, 120, 90+10, 90) = 120 | 130 | 130 | 120 | 0 |

Project finish = day 130 = 2027-05-14. Critical path A → E (float 0).
Float = LS − ES. For a delivery this is also the slack on the arrival date (latest arrival = LS).

## Joint Monte Carlo (5 given draws) and delay caused

Unrolled, finish = max(A + 30, B + 50, max(D, C + 15) + 50, E + 10) where the letters are arrival days.

| draw | A | B | C | D | E | A+30 | B+50 | max(D,C+15)+50 | E+10 | finish |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 130 | 60 | 30 | 50 | 140 | 160 | 110 | 100 | 150 | 160 |
| 2 | 100 | 60 | 30 | 90 | 145 | 130 | 110 | 140 | 155 | 155 |
| 3 | 115 | 60 | 30 | 50 | 70 | 145 | 110 | 100 | 80 | 145 |
| 4 | 100 | 85 | 30 | 92 | 70 | 130 | 135 | 142 | 80 | 142 |
| 5 | 100 | 60 | 30 | 50 | 70 | 130 | 110 | 100 | 80 | 130 |

P80 uses the nearest-rank rule (the ceil(0.8 n)-th smallest; `numpy.percentile(..., method="inverted_cdf")`).
Sorted finishes 130, 142, 145, 155, 160 → P80 = 4th = **155**.

"Item on time" = its arrival capped at the planned arrival (`min(sample, plan)`), every other item as sampled.

- A on time (A = 100): draw 1 → max(130,110,100,150) = 150; draw 3 → 130. Sorted 130,130,142,150,155 → P80 150 → **delay caused 5**.
- B on time (B = 60): draw 4 → max(130,110,142,80) = 142 (unchanged) → P80 155 → **0**.
- C is never late → **0**.
- D on time (D = 50): draw 2 → 155 (E binds), draw 4 → max(130,135,100,80) = 135. Sorted 130,135,145,155,160 → P80 155 → **0**.
- E on time (E = 70): draw 1 → 160 (A binds), draw 2 → 140. Sorted 130,140,142,145,160 → P80 145 → **delay caused 10**.

Ranking by delay caused: E (10), A (5), then B, C, D (0, ties broken by code).

## Latest safe PO date for A

A must be on site by its latest start, day 100 = 2027-04-14. With fabrication fixed at 12 weeks (84 days),
transport 4, customs 0 and site buffer 2 days, PO→site = 90 days at every percentile, so P80 = 90 and
latest safe PO date = 2027-04-14 − 90 days = **2027-01-14** ("Place PO by 14 Jan 2027 (P80)").

## Suez + Cape

Lane HAM-SUEZ-MAA (base 24 days) has the alternative HAM-CAPE-MAA (36 days). A Suez event and a Cape event are
two branches of one route choice: per draw the cargo goes either via Suez (Suez delay) or via the Cape
(12 extra days + Cape delay), whichever is shorter. The two delays are never added.
