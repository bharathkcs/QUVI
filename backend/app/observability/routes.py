"""GET /healthz (liveness), GET /readyz (readiness), GET /metrics (internal Prometheus scrape) on the root paths (W9).

/api/v1/healthz and /api/v1/readyz stay as they were for existing clients."""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.db import get_session
from app.observability import metrics, probes, settings

router = APIRouter(include_in_schema=False)
NO_STORE = {"Cache-Control": "no-store"}
NOT_READY_STATUS = 503
MIGRATIONS_OK_WHEN_OPTIONAL = {"head", "unversioned"}


@router.get("/healthz")
def healthz() -> JSONResponse:
    """Process is up. Touches nothing else, so a slow database never restarts a healthy container."""
    return JSONResponse({"status": "ok"}, headers=NO_STORE)


def _migrations_ok(status: str) -> bool:
    return status == "head" if settings.require_migrations() else status in MIGRATIONS_OK_WHEN_OPTIONAL


@router.get("/readyz")
def readyz() -> JSONResponse:
    database, storage = probes.check_database(), probes.check_storage()
    mig = probes.migration_status() if database.ok else probes.MigrationState(status="error", current=None, head=None)
    ready = database.ok and storage.ok and _migrations_ok(mig.status)
    body: dict[str, Any] = {
        "status": "ready" if ready else "not_ready",
        "checks": {"database": {"ok": database.ok, "detail": database.detail},
                   "storage": {"ok": storage.ok, "detail": storage.detail},
                   "migrations": {"ok": _migrations_ok(mig.status), "status": mig.status, "current": mig.current, "head": mig.head}},
    }
    return JSONResponse(body, status_code=200 if ready else NOT_READY_STATUS, headers=NO_STORE)


def _authorised(request: Request) -> bool:
    token = settings.metrics_token()
    if not token:
        return True
    given = request.headers.get("authorization", "")
    return hmac.compare_digest(given.encode(), f"Bearer {token}".encode())


@router.get("/metrics")
def scrape(request: Request, db: Session = Depends(get_session)) -> PlainTextResponse:
    # Off, or a wrong token: the same plain 404 as any unknown path, so the endpoint is not discoverable.
    if not settings.metrics_enabled() or not _authorised(request):
        raise HTTPException(404, "Not found")
    return PlainTextResponse(metrics.render_all(db), media_type=metrics.CONTENT_TYPE, headers=NO_STORE)
