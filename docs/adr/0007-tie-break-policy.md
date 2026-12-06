# ADR-0007: Tie-break policy for close bids (BR-21 amendment)

Status: accepted. Supersedes the BR-21 / A3-08 wording "within 1% prefer shorter delivery".

## Context
When two eligible bids are within 1% of the lowest leveled total, the original rule silently picked the faster
one. That overrides price on a weak signal: a 1% gap can be real money, and a faster date only matters when the
schedule is tight. Two sealed first-run packages were lost to this rule.

## Decision
Inside the tie band (`tie_band_pct`, default 1%):
1. Recommend the lower leveled price.
2. Unless another bid in the band is faster by at least `tie_delivery_advantage_weeks` (default 4, runtime
   setting) AND delivery matters: the package is on the critical path, or its float (weeks) is below the
   delivery gap. Then recommend the fastest such bid.
3. Always show the tie: both totals, the absolute gap in words, the delivery difference, and set award readiness
   to `READY_WITH_CONDITIONS` with "buyer decides: price gap INR x vs y weeks faster".
Ranking is invariant to vendor order (ties on price break by validity, then name). Unpriced or non-comparable
bids are never ranked.

## Consequences
A person still decides close calls, but price is never overridden silently. Unknown schedule information means
price wins. The old behaviour is reachable only by setting the advantage low and marking the package critical.
Covered by `tests/test_a3_step2.py` (tie tests) and `tests/test_a3_ranking_properties.py` (Hypothesis).

## Addendum: coverage gaps (review of W2-A3)
- If the cheapest bid in the band states no delivery, it wins outright: with no schedule claim to compare there is nothing to weigh against price (price wins on unknown information).
- `delivery_matters` takes the minimum float across all package items, so one zero-float item makes the whole package critical-path. This is deliberate and conservative.
- Delivery weeks are vendor-stated and unverified. Values outside 1-104 weeks are kept as stated but flagged (`DELIVERY_IMPLAUSIBLE`, with a warning) and treated as "not stated" in the tie band: such a bid cannot win the band on delivery, and a cheapest bid with a flagged delivery wins on price; the output labels delivery as vendor-stated.
- `tie_delivery_advantage_weeks` is validated to 1-52.
- Ranking eligibility also requires no unpriced scope, a leveled total and no block reasons (missing FX, currency mismatch).
