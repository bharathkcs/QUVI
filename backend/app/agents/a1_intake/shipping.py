"""Shipping notices in the mailbox (TRACK03 Step 10): "your order has shipped", advance shipping notices (ASN), carrier
emails. Reads the tracking number, carrier, ship date, ETA and the item / PO references, each with the printed line it
came from. An email is a notice only when it says it shipped AND gives a tracking number or an ETA; anything else
(quotes, schedules, meeting notes) is left to the normal intake. Nothing is guessed: a field not printed stays None.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

_SHIPPED = re.compile(r"\b(has\s+(?:been\s+)?shipped|have\s+shipped|was\s+shipped|shipment\s+(?:notification|notice|confirmation)|"
                      r"advance\s+ship(?:ping|ment)\s+notice|\bASN\b|dispatched|out\s+for\s+delivery|in\s+transit)\b", re.I)
_TRACKING = re.compile(r"\b(?:tracking|waybill|air\s*waybill|AWB|B/?L|bill\s+of\s+lading|consignment)\s*(?:no\.?|number|#|id)?\s*[:#]?\s*"
                       r"([A-Z0-9][A-Z0-9\-]{7,34})\b", re.I)
_UPS = re.compile(r"\b1Z[0-9A-Z]{16}\b")
_CARRIERS = ("UPS", "FedEx", "DHL", "USPS", "TNT", "Blue Dart", "Maersk", "MSC", "CMA CGM", "Hapag-Lloyd", "Old Dominion",
             "XPO", "Estes", "Saia", "R+L Carriers", "ABF", "Delhivery", "Gati", "VRL")
_ETA = re.compile(r"\b(?:ETA|estimated\s+(?:delivery|arrival)(?:\s+date)?|expected\s+(?:delivery|arrival)(?:\s+date)?|"
                  r"delivery\s+(?:date|by)|arriv(?:es|ing)\s+(?:on|by))\s*[:\-]?\s*(.{6,30})", re.I)
_SHIP_DATE = re.compile(r"\b(?:ship(?:ped)?\s+(?:date|on)|date\s+shipped|dispatch(?:ed)?\s+(?:date|on))\s*[:\-]?\s*(.{6,30})", re.I)
_PO = re.compile(r"\b(?:PO|P\.O\.|purchase\s+order)\s*(?:no\.?|number|#)?\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{3,30})\b", re.I)
_DATE_FORMS = ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y",
               "%d-%b-%Y", "%d.%m.%Y")


@dataclass
class ShipNotice:
    tracking_number: str | None = None
    carrier: str | None = None
    ship_date: date | None = None
    eta: date | None = None
    item_codes: list[str] = field(default_factory=list)
    po_refs: list[str] = field(default_factory=list)
    evidence: dict[str, str] = field(default_factory=dict)       # field -> the printed line it was read from


def parse_date(text: str) -> date | None:
    """The first date at the start of `text` in a common form (ISO, US m/d/Y, '15 March 2027', 'Mar 17, 2027')."""
    t = re.sub(r"\s+", " ", text.strip().strip(".,;")).replace("Sept", "Sep")
    for n in range(min(len(t), 20), 5, -1):
        chunk = t[:n].strip(" .,;")
        for fmt in _DATE_FORMS:
            try:
                return datetime.strptime(chunk, fmt).date()
            except ValueError:
                continue
    return None


def _line_of(text: str, start: int) -> str:
    a = text.rfind("\n", 0, start) + 1
    b = text.find("\n", start)
    return text[a:b if b >= 0 else len(text)].strip()[:200]


def _dated(rx: re.Pattern[str], text: str) -> tuple[date | None, str | None]:
    for m in rx.finditer(text):
        d = parse_date(m.group(1))
        if d is not None:
            return d, _line_of(text, m.start())
    return None, None


def _tracking(text: str) -> tuple[str | None, str | None]:
    m = _UPS.search(text) or _TRACKING.search(text)
    if not m:
        return None, None
    num = m.group(1) if m.re is _TRACKING else m.group(0)
    return (num, _line_of(text, m.start())) if any(ch.isdigit() for ch in num) else (None, None)


def _refs(text: str, item_codes: list[str]) -> tuple[list[str], list[str]]:
    items = [c for c in item_codes if re.search(rf"(?<![A-Za-z0-9]){re.escape(c)}(?![A-Za-z0-9])", text, re.I)]
    pos = list(dict.fromkeys(m.group(1) for m in _PO.finditer(text) if any(ch.isdigit() for ch in m.group(1))))
    return items, pos


def parse_shipping(subject: str, body: str, item_codes: list[str]) -> ShipNotice | None:
    """A ShipNotice when the email says it shipped and gives a tracking number or an ETA; else None."""
    text = f"{subject}\n{body or ''}"[:20000]
    if not _SHIPPED.search(text):
        return None
    n = ShipNotice()
    n.tracking_number, tline = _tracking(text)
    n.eta, eline = _dated(_ETA, text)
    if n.tracking_number is None and n.eta is None:
        return None
    n.ship_date, sline = _dated(_SHIP_DATE, text)
    n.carrier = next((c for c in _CARRIERS if re.search(rf"(?<![A-Za-z]){re.escape(c)}(?![A-Za-z])", text, re.I)), None)
    if n.carrier is None and n.tracking_number and _UPS.fullmatch(n.tracking_number):
        n.carrier = "UPS"
    n.item_codes, n.po_refs = _refs(text, item_codes)
    n.evidence = {k: v for k, v in (("tracking", tline), ("eta", eline), ("ship_date", sline)) if v}
    return n
