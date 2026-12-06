"""CORS locked to the configured origins (CORS_ORIGINS, comma-separated).

The production UI is served by FastAPI from the same origin, so CORS only matters for the Next dev server
(http://localhost:3000) or a separately hosted front end. Wildcards and the opaque `null` origin are refused:
cookies are credentials, and `*` with credentials would let any site read signed-in responses."""
from __future__ import annotations

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app.config import get_settings

ALLOWED_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
ALLOWED_HEADERS = ["Content-Type", "X-Request-ID", "X-CSRF-Token", "Accept-Language"]
EXPOSED_HEADERS = ["X-Request-ID", "X-Next-Cursor", "X-Total-Count", "Retry-After"]
PREFLIGHT_MAX_AGE_S = 600
_REFUSED = {"*", "null"}


def allowed_origins(raw: str | None = None) -> list[str]:
    value = get_settings().cors_origins if raw is None else raw
    out: list[str] = []
    for part in value.split(","):
        origin = part.strip().rstrip("/")
        if origin and origin not in _REFUSED and origin.startswith(("http://", "https://")) and origin not in out:
            out.append(origin)
    return out


def install(app: FastAPI) -> None:
    app.add_middleware(CORSMiddleware, allow_origins=allowed_origins(), allow_credentials=True, allow_methods=ALLOWED_METHODS,
                       allow_headers=ALLOWED_HEADERS, expose_headers=EXPOSED_HEADERS, max_age=PREFLIGHT_MAX_AGE_S)
