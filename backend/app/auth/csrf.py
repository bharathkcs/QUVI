"""CSRF defence for cookie-authenticated, state-changing requests (ADR 0008).

Choice: verify the request's origin with standard headers (OWASP "Verifying Origin With Standard Headers") on top of
SameSite=Lax cookies, instead of a double-submit token. For POST/PUT/PATCH/DELETE under /api/ and the console:

1. `Sec-Fetch-Site: cross-site` is refused (modern browsers always send it);
2. otherwise the `Origin` header (or, when absent, the `Referer`) must be the API's own host or a configured origin
   (CORS_ORIGINS, APP_BASE_URL, API_BASE_URL);
3. a request with neither header comes from a non-browser client (curl, the MCP server, tests) and carries no
   ambient browser credentials, so it passes.

No front-end change is needed, and the login itself is covered (login CSRF).
"""
from __future__ import annotations

import logging
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings

log = logging.getLogger("app.auth")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CROSS_SITE = "cross-site"
SAME_SITE = "same-site"     # a sibling subdomain: only allowed when its Origin/Referer is a trusted one


def _netloc(url: str) -> str | None:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return parts.netloc.lower()


def trusted_origins() -> frozenset[str]:
    s = get_settings()
    raw = [*s.cors_origins.split(","), s.app_base_url, s.api_base_url]
    return frozenset(n for n in (_netloc(o) for o in raw if o.strip()) if n)


def origin_allowed(origin: str, host: str, allowed: frozenset[str]) -> bool:
    """`origin` is a full origin/referer URL; `allowed` holds origins or bare netlocs."""
    net = _netloc(origin)
    if net is None:
        return False                                               # "null" and other opaque origins
    allowed_nets = {(_netloc(a) or a.lower()) for a in allowed}
    return net == host.lower() or net in allowed_nets


def violation(method: str, path: str, headers: Headers) -> str | None:
    """A short reason when the request must be refused, else None."""
    if method not in UNSAFE_METHODS or not _protected_path(path):
        return None
    site = headers.get("sec-fetch-site", "").lower()
    if site == CROSS_SITE:
        return "cross-site fetch metadata"
    source = headers.get("origin") or headers.get("referer")
    if not source:
        return "same-site fetch without origin" if site == SAME_SITE else None
    if origin_allowed(source, headers.get("host", ""), trusted_origins()):
        return None
    return "untrusted origin"


def _protected_path(path: str) -> bool:
    from app.api.routes_admin import PREFIX
    return path.startswith("/api/") or path.startswith(f"/{PREFIX}")


class CsrfOriginMiddleware:
    """Pure ASGI middleware (does not buffer streaming responses)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            reason = violation(scope["method"], scope["path"], Headers(scope=scope))
            if reason:
                log.warning("csrf rejected", extra={"path": scope["path"], "reason": reason})
                body = {"type": "csrf_rejected", "title": "This request came from another site and was blocked.", "status": 403}
                await JSONResponse(body, status_code=403, media_type="application/problem+json")(scope, receive, send)
                return
        await self.app(scope, receive, send)
