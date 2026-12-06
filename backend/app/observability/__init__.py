"""Operations surface (W9): health/readiness probes, Prometheus metrics, optional error tracking.

`install(app)` is the single hook main.py calls."""
from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from starlette.responses import Response

UNMATCHED_ROUTE = "other"           # 404s and the static UI mount: one label, so random paths add no series
SKIPPED_PATHS = ("/metrics",)


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    is_endpoint = bool(getattr(route, "methods", None))       # a real route; Mounts (static UI) and 404s have no methods
    return path if is_endpoint and isinstance(path, str) else UNMATCHED_ROUTE


def install(app: FastAPI) -> None:
    from app.observability import errors, metrics
    from app.observability.routes import router

    errors.init_error_tracking()
    app.include_router(router)

    @app.middleware("http")
    async def _measure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path in SKIPPED_PATHS:
            return await call_next(request)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            metrics.observe_request(request.method, _route_template(request), status, time.perf_counter() - started)
