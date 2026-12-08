"""Carrier / visibility API adapters (TRACK03 Step 10). Interface only: a live adapter (e.g. AfterShip, project44) makes
outbound calls with a paid key, so none is wired until the owner approves one; then it implements `CarrierTracker` and
`make_carrier()` returns it when CARRIER_TRACKING=on. Until then ETAs come from shipping-notice emails and the manual
*Update ETA*, both stamped on the item passport."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class TrackingStatus:
    carrier: str
    tracking_number: str
    eta: date | None
    status: str                       # e.g. in_transit | delivered | exception
    source_url: str | None            # the carrier page the status was read from


class CarrierTracker:
    name = "carrier"

    def status(self, carrier: str, tracking_number: str) -> TrackingStatus | None:
        raise NotImplementedError


def tracking_on() -> bool:
    return os.getenv("CARRIER_TRACKING", "off").strip().lower() in ("on", "true", "1", "yes")


def make_carrier() -> CarrierTracker | None:
    """The configured live adapter; None while CARRIER_TRACKING is off or no adapter is approved and wired."""
    if not tracking_on():
        return None
    return None
