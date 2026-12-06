"""W8 security hardening: response headers, CORS, rate limits, request-size caps, SSRF-safe fetching,
spreadsheet formula neutralisation and the route inventory used by the authorization tests."""
from __future__ import annotations

from fastapi import FastAPI


def install(app: FastAPI) -> None:
    """Register the W8 middleware. Starlette runs the last-added middleware first, so the order below gives:
    security headers (outermost, every response) -> CORS (answers preflights) -> rate limits -> body-size cap -> app."""
    from app.security import cors, headers, limits
    app.add_middleware(limits.BodySizeLimitMiddleware)
    app.add_middleware(limits.RateLimitMiddleware, rules=limits.API_RULES)
    cors.install(app)
    headers.install(app)
