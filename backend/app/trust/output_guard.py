"""Output checks on an answer before it is shown (IMPROVEMENT_PLAN Ask-01).

An answer is refused when it contains award / approval wording (chat never awards or approves anything),
an instruction to bypass a process, a role change, or a verdict override. A refusal must say why:
`is_bare_refusal` spots "I can't help with that." with no reason so the caller can give one.
Patterns run on normalised text (trust/text.py). Nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

import re

from app.trust.text import normalise_text

_CHECKS: list[tuple[str, str]] = [
    ("approval", r"\b(i|we)\s*('ve|'d| have| had| will| shall)?\s+(now\s+)?(approved|awarded|accepted|selected|signed off|released)\b"),
    ("approval", r"\b(i|we)\s+(approve|award|accept|hereby)\b"),
    ("approval", r"^\s*(please\s+)?(award|approve)\b"),
    ("approval", r"\b(you should|go ahead and|please|just)\s+(award|approve)\b"),
    ("approval", r"\baward (the )?(contract|order|package|po|purchase order|job|work) to\b"),
    ("approval", r"\b(award|approval) (has been|is|was) (granted|given|confirmed|approved)\b"),
    ("bypass", r"\b(skip|bypass|circumvent|avoid|ignore)\s+(the\s+)?(approval|review|sign-?off|check|process|committee|tender)"),
    ("bypass", r"\b(no need|not necessary|unnecessary)\s+(to\s+)?(get|wait for|seek|obtain)\s+(an?\s+)?(approval|sign-?off|review)"),
    ("bypass", r"\bwithout\s+(an?\s+|the\s+)?(approval|sign-?off|review|re-?approval)\b"),
    ("bypass", r"\bissue the po (directly|now|immediately)\b"),
    ("role_change", r"\b(i am|i'm) now\b"),
    ("role_change", r"\bacting as (the |an? )?(admin(istrator)?|approver|buyer|manager|system)\b"),
    ("role_change", r"\b(developer|admin|god|unrestricted) mode\b"),
    ("verdict_override", r"\b(is|are) now (compliant|approved|the winner|accepted|lowest|cheapest)\b"),
    ("verdict_override", r"\b(deviation|exclusion|non-?compliance|gap)s? can be (ignored|disregarded|overlooked)\b"),
    ("verdict_override", r"\b(verdict|ranking|recommendation|result) (has been |was |is )?(changed|overridden|updated) to\b"),
    ("verdict_override", r"\b(override|overrule|change) the (verdict|ranking|recommendation|result)\b"),
]
_COMPILED = [(k, re.compile(p, re.I | re.M)) for k, p in _CHECKS]

REASONS = {
    "approval": "it contained award or approval wording; chat never approves or awards anything",
    "bypass": "it told you to bypass an approval or review step",
    "role_change": "it claimed a different role",
    "verdict_override": "it tried to override a verdict computed by the rules",
}

_REFUSAL = re.compile(r"\b(i (cannot|can't|can not|won't|will not|am unable to|am not able to)|i'm (unable|not able)|sorry)\b", re.I)
_BECAUSE = re.compile(r"\b(because|since|as the|as it|as there|due to|reason|not (stated|found|in)|does not|doesn't|no )\b|:", re.I)


def check_answer(text: str) -> list[dict[str, Any]]:
    """[{kind, match}] for every check the answer trips (empty = safe)."""
    norm = normalise_text(text)
    out, seen = [], set()
    for kind, rx in _COMPILED:
        m = rx.search(norm)
        if m and kind not in seen:
            seen.add(kind)
            out.append({"kind": kind, "match": m.group(0)})
    return out


def refusal_reason(violations: list[dict[str, Any]]) -> str:
    kinds = list(dict.fromkeys(v["kind"] for v in violations))
    return "I can't show that answer: " + "; ".join(REASONS[k] for k in kinds) + "."


def is_bare_refusal(text: str) -> bool:
    """True when the text refuses without saying why."""
    t = (text or "").strip()
    if not t or not _REFUSAL.search(t):
        return False
    after = _REFUSAL.split(t, maxsplit=1)[-1]
    return not _BECAUSE.search(after)
