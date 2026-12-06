"""IEC 60529 IP code, digit by digit (A4-05). First digit = solids, second = water; 'X' = not tested.
A water digit of 7 or 8 (immersion) does not cover 5 or 6 (jets): separate tests."""
from __future__ import annotations

import re

from app.rules.checks import CheckInput, register
from app.rules.verdict import COMPLIES, DEVIATES, NEEDS_REVIEW, Verdict

_IPRE = re.compile(r"^IP([0-6X])([0-9X])$")


def decide_ip(spec_value: object, sub_value: object) -> Verdict:
    sp = _IPRE.match(re.sub(r"\s+", "", str(spec_value)).upper())
    su = _IPRE.match(re.sub(r"\s+", "", str(sub_value)).upper())
    if not sp or not su:
        return Verdict(NEEDS_REVIEW, f"IP rating not readable: {spec_value} / {sub_value}")
    review = False
    for i, name in ((1, "solids"), (2, "water")):
        need, got = sp.group(i), su.group(i)
        if need == "X":
            continue
        if got == "X":
            review = True                                     # not tested / not stated: cannot say it complies
            continue
        n, g = int(need), int(got)
        if g < n:
            return Verdict(DEVIATES, f"{sub_value} {name} digit {g} < required {n} ({spec_value})")
        if i == 2 and g >= 7 and n in (5, 6):
            review = True
    if review:
        return Verdict(NEEDS_REVIEW, f"{sub_value} does not state or cover every digit of {spec_value}; engineer to confirm")
    return Verdict(COMPLIES, f"{sub_value} meets {spec_value} digit by digit")


@register("ip_rating")
def ip_rating(inp: CheckInput) -> Verdict:
    return decide_ip(inp.spec_value, inp.sub_value)
