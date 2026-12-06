"""Security response headers (W8, OWASP Secure Headers).

HTML pages (the Next.js static export, the vendor portal shell, the console page) get a hash-based CSP: Next's
static export carries inline bootstrap scripts (`self.__next_f.push(...)`), so instead of `'unsafe-inline'` the
middleware buffers each HTML response, hashes every inline <script> body (SHA-256) and lists the hashes in
`script-src`. Styles keep `'unsafe-inline'` because React renders `style="..."` attributes into the static HTML;
style injection cannot run code. JSON responses get `default-src 'none'`. Files (PDF, PNG, ZIP) get no CSP so the
browser's own PDF viewer keeps working; `nosniff` still applies. HSTS is sent only over https (directly, or via
X-Forwarded-Proto when TRUST_PROXY_HEADERS=true). A header a route already set is never overwritten.

Pure ASGI middleware: streaming responses (SSE) pass through unbuffered."""
from __future__ import annotations

import base64
import hashlib
import os
import re

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HSTS_MAX_AGE_S = 31_536_000                     # one year
_INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.I | re.S)
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_PAGE_DIRECTIVES = ("default-src 'self'", "img-src 'self' data: blob:", "font-src 'self' data:",
                    "style-src 'self' 'unsafe-inline'", "connect-src 'self'", "worker-src 'self' blob:", "manifest-src 'self'",
                    "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'")
BASELINE: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def inline_script_hashes(html: str) -> list[str]:
    """CSP source expressions ('sha256-...') for every inline <script> body, in document order, without duplicates."""
    out: list[str] = []
    for m in _INLINE_SCRIPT.finditer(html):
        digest = base64.b64encode(hashlib.sha256(m.group(1).encode("utf-8")).digest()).decode()
        h = f"'sha256-{digest}'"
        if h not in out:
            out.append(h)
    return out


def page_csp(script_hashes: list[str]) -> str:
    script_src = " ".join(["script-src 'self'", *script_hashes])
    return "; ".join([*_PAGE_DIRECTIVES, script_src])


def _is_https(scope: Scope) -> bool:
    if str(scope.get("scheme", "")) == "https":
        return True
    if os.getenv("TRUST_PROXY_HEADERS", "false") != "true":
        return False
    for k, v in scope.get("headers") or []:
        if k == b"x-forwarded-proto":
            return bool(v.decode("latin-1").split(",")[0].strip().lower() == "https")
    return False


def _apply(headers: MutableHeaders, https: bool, csp: str | None) -> None:
    for k, v in BASELINE.items():
        if k not in headers:
            headers[k] = v
    if csp and "content-security-policy" not in headers:
        headers["Content-Security-Policy"] = csp
    if https and "strict-transport-security" not in headers:
        headers["Strict-Transport-Security"] = f"max-age={HSTS_MAX_AGE_S}; includeSubDomains"


def _kind(headers: MutableHeaders) -> str:
    ctype = headers.get("content-type", "").lower()
    if ctype.startswith("text/html"):
        return "html"
    return "json" if "json" in ctype else "other"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        https = _is_https(scope)
        start: Message | None = None
        chunks: list[bytes] = []

        async def wrapped(message: Message) -> None:
            nonlocal start
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if _kind(headers) == "html":
                    start = message                                   # hold until the whole page is known
                    return
                _apply(headers, https, API_CSP if _kind(headers) == "json" else None)
                await send(message)
                return
            if start is None:
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            body = b"".join(chunks)
            _apply(MutableHeaders(scope=start), https, page_csp(inline_script_hashes(body.decode("utf-8", "replace"))))
            await send(start)
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self.app(scope, receive, wrapped)


def install(app: Starlette) -> None:
    """Register on a FastAPI/Starlette app (outermost, so every response passes through it)."""
    app.add_middleware(SecurityHeadersMiddleware)
