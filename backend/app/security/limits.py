"""Rate limits for the expensive or abusable endpoints, and a request-body size cap (W8).

Rule table (per minute, env-overridable): ask 20, uploads 30, MCP 120 per client. A client is the signed-in user
(hash of the session cookie) when there is one, otherwise the IP. Counts live in `app.ratelimit` (Redis when
REDIS_URL is set, so replicas share them). Login throttling is W1's (per email lockout + per IP, app.auth.limits);
bid links keep their own 30/min limit in main.py. RATE_LIMITS=off switches this table off (the test suite does,
tests/test_security_limits.py switches it back on).

The body cap refuses a request before the endpoint reads it: by Content-Length when present, and by counting
bytes for chunked uploads. Default: MAX_REQUEST_MB, else twice INTAKE_MAX_FILE_MB."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import ratelimit
from app.config import get_settings

SESSION_COOKIE = "pd_uid"
MB = 1024 * 1024
BODY_CAP_FILE_MULTIPLE = 2


@dataclass(frozen=True)
class Rule:
    name: str
    methods: frozenset[str]
    pattern: re.Pattern[str]
    env: str
    default_per_min: int

    def matches(self, method: str, path: str) -> bool:
        return method in self.methods and bool(self.pattern.match(path))

    def per_min(self) -> int:
        try:
            return max(1, int(os.getenv(self.env, str(self.default_per_min))))
        except ValueError:
            return self.default_per_min


_POST = frozenset({"POST"})
_UPLOADS = re.compile(r"^/api/v1/(projects/[^/]+/(documents|files|datasheets)|packages/[^/]+/bids/(?:upload|suggest-name)|items/[^/]+/submittals"
                      r"|intake/email|demo/upload|portal/[^/]+/submit)/?$")
API_RULES: tuple[Rule, ...] = (
    Rule("ask", _POST, re.compile(r"^/api/v1/ask/?$"), "RATE_LIMIT_ASK_PER_MIN", 20),
    Rule("upload", _POST, _UPLOADS, "RATE_LIMIT_UPLOAD_PER_MIN", 30),
    Rule("delivery_history", _POST, re.compile(r"^/api/v1/(items/[^/]+/delivered|vendors/delivery-history/import)/?$"),
         "RATE_LIMIT_DELIVERY_HISTORY_PER_MIN", 30),
    Rule("agents", _POST, re.compile(r"^/api/v1/agents/"), "RATE_LIMIT_AGENTS_PER_MIN", 20),   # TRACK03 Step 5
)
MCP_RULES: tuple[Rule, ...] = (
    Rule("mcp", frozenset({"GET", "POST", "DELETE"}), re.compile(r"^/mcp"), "RATE_LIMIT_MCP_PER_MIN", 120),
)


def enabled() -> bool:
    return os.getenv("RATE_LIMITS", "on").lower() not in ("off", "false", "0")


def _header(scope: Scope, name: bytes) -> str:
    for k, v in scope.get("headers") or []:
        if k == name:
            return str(v.decode("latin-1"))
    return ""


def _cookie(scope: Scope, name: str) -> str | None:
    for part in _header(scope, b"cookie").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name and v:
            return v
    return None


def client_key(scope: Scope) -> str:
    """The signed-in user's cookie hash, else the client IP (X-Forwarded-For only with TRUST_PROXY_HEADERS=true)."""
    cookie = _cookie(scope, SESSION_COOKIE)
    if cookie:
        return "u:" + ratelimit.token_key(cookie)
    fwd = _header(scope, b"x-forwarded-for")
    if fwd and os.getenv("TRUST_PROXY_HEADERS", "false") == "true":
        return "ip:" + fwd.split(",")[0].strip()
    client = scope.get("client")
    return "ip:" + (client[0] if client else "unknown")


def problem(status: int, kind: str, title: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"type": kind, "title": title, "status": status}, status_code=status,
                        media_type="application/problem+json", headers=headers)


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, rules: tuple[Rule, ...] = API_RULES) -> None:
        self.app, self.rules = app, rules

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and enabled():
            rule = next((r for r in self.rules if r.matches(scope["method"], scope["path"])), None)
            if rule is not None:
                ok, retry = ratelimit.hit(f"w8:{rule.name}:{client_key(scope)}", rule.per_min())
                if not ok:
                    resp = problem(429, "rate_limited", "Too many requests. Please wait a minute and try again.",
                                   {"Retry-After": str(retry)})
                    await resp(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def max_request_bytes() -> int:
    raw = os.getenv("MAX_REQUEST_MB")
    if raw and raw.isdigit():
        return int(raw) * MB
    return BODY_CAP_FILE_MULTIPLE * get_settings().intake_max_file_mb * MB


class _TooLarge(HTTPException):
    """Raised from the counting receive() when a chunked body passes the cap. An HTTPException, so FastAPI's body
    parser re-raises it unchanged (it turns other errors into 400) and the problem+json handler answers 413."""

    def __init__(self) -> None:
        super().__init__(413, "The upload is too large.")


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int | None = None) -> None:
        self.app, self.max_bytes = app, max_bytes

    def _too_large(self) -> JSONResponse:
        cap_mb = max(1, (self.max_bytes or max_request_bytes()) // MB)
        return problem(413, "payload_too_large", f"The upload is too large. The limit is {cap_mb} MB per request.")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cap = self.max_bytes or max_request_bytes()
        declared = _header(scope, b"content-length")
        if declared.isdigit() and int(declared) > cap:
            await self._too_large()(scope, receive, send)
            return
        seen = 0
        started = False

        async def counting_receive() -> Message:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > cap:
                    raise _TooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _TooLarge:
            if started:
                raise
            await self._too_large()(scope, receive, send)


def install_mcp(app: Starlette) -> None:
    """MCP over HTTP: the same limiter with the MCP rule (RATE_LIMIT_MCP_PER_MIN) and the body cap."""
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware, rules=MCP_RULES)
