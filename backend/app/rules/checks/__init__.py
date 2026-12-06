"""Check-skill registry (IMPROVEMENT_PLAN A4-10).

One check = one function in one module of this package, registered by name:

    @register("ip_rating")
    def ip_rating(inp: CheckInput) -> Verdict | None: ...

A check returns a Verdict, or None when it has nothing to say (modifier checks such as
`equivalent` and `basis` only speak when they find a problem). Checks are pure and
deterministic; nothing here calls a model.
"""
from __future__ import annotations
from typing import Any

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field

from app.rules.verdict import Verdict

CheckFn = Callable[["CheckInput"], "Verdict | None"]
_REGISTRY: dict[str, CheckFn] = {}
_MODULES = ("numeric", "range", "ip_rating", "standard", "equivalent", "basis")


@dataclass(frozen=True)
class CheckInput:
    spec_value: Any = None          # number, text or range as read from the spec
    spec_unit: str | None = None
    sub_value: Any = None           # number, text or range as offered
    sub_unit: str | None = None
    spec_text: str = ""             # the spec clause as written
    sub_text: str = ""              # the offered value as written
    extra: dict[str, Any] = field(default_factory=dict)


class UnknownCheck(KeyError):
    pass


def register(name: str) -> Callable[[CheckFn], CheckFn]:
    def deco(fn: CheckFn) -> CheckFn:
        if name in _REGISTRY and _REGISTRY[name] is not fn:
            raise ValueError(f"check '{name}' is already registered")
        _REGISTRY[name] = fn
        return fn
    return deco


def _load() -> None:
    for mod in _MODULES:
        importlib.import_module(f"{__name__}.{mod}")


def get_check(name: str) -> CheckFn:
    _load()
    try:
        return _REGISTRY[name]
    except KeyError:
        raise UnknownCheck(name) from None


def run_check(name: str, inp: CheckInput) -> Verdict | None:
    return get_check(name)(inp)


def registered() -> tuple[str, ...]:
    _load()
    return tuple(sorted(_REGISTRY))
