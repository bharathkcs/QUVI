# ADR-0010: Lead time bands for new categories and vendors with a record; real-data importers

Status: accepted.

## Context
On the generation-3 sealed set 70% of the orders were in categories the model never saw and fell to the fixed "quote only"
band (0.90 to 1.35 times the quote); coverage of the P10-P90 band was 0.597 against a nominal 0.80. The vendor delivery
record moved only the model path and needed five past orders, with a weight n/(n+5) that over-shrinks when vendors differ
as much as they do between themselves.

## Decision
- A category with no calibration rows has no band of its own. The quote-only band is the dev-history conformal offsets
  (-0.186 / +0.181 in log terms around +0.069) widened 1.8 times: the prior is that the spread between categories is as
  large as the spread inside one, plus a margin for a shifted regime. It is a prior, set once in `config/risk.yaml`.
- The vendor record now also moves and widens the quote-only band. Three past orders are enough, the weight is n/(n+2), and
  the uncertainty of the shift includes the vendor-to-vendor spread (0.10 log) that the category mean cannot replace.
- Real data comes in through CSV or XLSX importers (RFQs, bids, purchase orders, vendor registries, debarment lists) that
  validate the whole file, refuse it with row numbers, and support a dry run. Live providers stay behind env flags and
  report NOT_CHECKED when off.

## Consequences
The quote-only band is wider and says so (low confidence, needs a person). Coverage on the generation-3 set rose from 0.597
to 0.74 (0.79 with the vendor record); the model path on known categories still under-covers when the real slip is far above
the dev history and is the open problem. The 1.8 factor was chosen knowing the first-run coverage of that set, so the
fresh hold-out, scored once after the fix, is the honest number.
