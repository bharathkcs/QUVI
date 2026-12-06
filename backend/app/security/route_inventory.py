"""Enumerate every HTTP route of the app, including routes inside included routers.

FastAPI >= 0.165 keeps included routers as lazy `_IncludedRouter` entries in `app.routes`, so a plain
`for r in app.routes` misses most endpoints. The authorization tests and reports/security.md use this walker
so no route can escape the authz table by accident."""
from __future__ import annotations
from typing import Any, cast

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute

_INCLUDED_ROUTER = "_IncludedRouter"


@dataclass(frozen=True)
class RouteInfo:
    method: str
    path: str
    route: APIRoute

    @property
    def dependencies(self) -> frozenset[str]:
        return frozenset(_dependency_names(self.route.dependant))

    @property
    def endpoint_name(self) -> str:
        fn = self.route.endpoint
        return f"{fn.__module__}.{fn.__name__}"


def _dependency_names(dep: Dependant) -> Iterator[str]:
    for sub in dep.dependencies:
        name = getattr(sub.call, "__name__", None)
        if name:
            yield name
        yield from _dependency_names(sub)


def _walk(routes: Iterable[BaseRoute], prefix: str) -> Iterator[tuple[str, BaseRoute]]:
    for r in routes:
        if type(r).__name__ == _INCLUDED_ROUTER:
            included = cast(Any, r)                    # FastAPI's private included-router route type, matched by name above
            inner = included.original_router
            ctx_prefix = getattr(included.include_context, "prefix", "") or ""
            yield from _walk(inner.routes, prefix + ctx_prefix)
        else:
            yield prefix, r


def api_routes(routes: Iterable[BaseRoute]) -> list[RouteInfo]:
    """One RouteInfo per (method, path) pair; HEAD/OPTIONS added implicitly by Starlette are skipped."""
    out: list[RouteInfo] = []
    for prefix, r in _walk(routes, ""):
        if not isinstance(r, APIRoute):
            continue
        for m in sorted(r.methods or ()):
            if m in ("HEAD", "OPTIONS"):
                continue
            out.append(RouteInfo(m, prefix + r.path, r))
    return out
