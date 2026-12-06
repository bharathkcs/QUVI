"""Convenience agent endpoints (by code/document), SSE stream, public runtime config, beacons, health."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from itsdangerous import BadData
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import runtime_config
from app.analytics import client_ip, geo, parse_ua, truncate_ip
from app.api.common import item_by_code, own_project, package_by_code
from app.conductor import events, workflow
from app.db import get_session
from app.deps import current_user
from app.errors import RedisError
from app.models import Document, UsageEvent, User
from app.storage import storage

router = APIRouter(prefix="/api/v1")


class LevelIn(BaseModel):
    project_id: str
    package_code: str


@router.post("/agents/a3/level", response_model=None)
def level_bids(body: LevelIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | None:
    p = own_project(db, user, body.project_id)
    pkg = package_by_code(db, p, body.package_code)
    if pkg.unsealed_at is None:
        raise HTTPException(409, "Bids are still sealed until the deadline (or Open early).")
    run = workflow.run_a3(db, p, pkg, trigger="user")
    if run is None:
        raise HTTPException(422, "At least two opened bids are needed to compare, or Bid Leveling is paused.")
    db.commit()
    return run.envelope


class SubmittalIn(BaseModel):
    project_id: str
    spec_document_id: str
    submittal_document_id: str
    item_code: str


@router.post("/agents/a4/check", response_model=None)
def check_submittal(body: SubmittalIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any] | None:
    p = own_project(db, user, body.project_id)
    spec, sub = db.get(Document, body.spec_document_id), db.get(Document, body.submittal_document_id)
    for d, k in ((spec, "spec"), (sub, "submittal")):
        if d is None or d.project_id != p.id:
            raise HTTPException(404, "Document not found in this project.")
        if d.kind != k:
            raise HTTPException(422, f"Document {d.filename} is a '{d.kind}', expected '{k}'.")
    it = item_by_code(db, p, body.item_code)
    assert spec is not None and sub is not None  # checked in the loop above (404 otherwise)
    run = workflow.on_submittal_received(db, p, it, spec, sub, trigger="user")
    if run is None:
        raise HTTPException(409, "Submittal Check is paused by the administrator.")
    db.commit()
    return run.envelope


@router.get("/events/stream", response_model=None)
async def stream(project_id: str | None = None, user: User = Depends(current_user)) -> StreamingResponse:
    q = events.subscribe()

    async def gen() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=20)
                    if project_id and msg.get("project_id") not in (None, project_id):
                        continue
                    yield events.sse_format(msg)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            events.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/runtime-config", response_model=None)
def runtime(db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.llm import router as llm
    out = runtime_config.public(db)
    m = llm.mode()                                     # J-02 badge: off | replay | live (cloud/local/hybrid shown as live)
    out["llm.mode"] = m if m in ("off", "replay") else "live"
    return out


class Beacon(BaseModel):
    events: list[dict[str, Any]]
    session_id: str | None = None
    screen: str | None = None
    language: str | None = None
    theme: str | None = None
    tz: str | None = None


_rate: dict[str, list[float]] = {}


@router.post("/t", response_model=None)
def beacon(body: Beacon, request: Request, db: Session = Depends(get_session)) -> dict[str, Any] | dict[str, int]:
    """22.5: batched browser beacons (max 50 events, 10 calls/min). Enriched with GeoIP and the device parse; writes
    usage events and upserts the analytics_sessions row. Honours ANALYTICS_ENABLED, the console switch and Do Not Track."""
    import time

    from app.analytics import analytics_allowed, upsert_session
    ip = client_ip(request)
    w = [t for t in _rate.get(ip, []) if t > time.time() - 60]
    if len(w) >= 10 or len(body.events) > 50 or not runtime_config.get(db, "features.analytics") or not analytics_allowed(request):
        return {"accepted": 0}
    _rate[ip] = w + [time.time()]
    uid = None
    if request.cookies.get("pd_uid"):
        try:
            from app.deps import _signer
            uid = _signer().loads(request.cookies["pd_uid"]).partition(":")[0]
        except (BadData, AttributeError):  # tampered/expired cookie, or a payload that is not "uid:epoch"
            uid = None
    ua, g = parse_ua(request.headers.get("user-agent", "")), geo(ip)
    for e in body.events:
        db.add(UsageEvent(user_id=uid, name=str(e.get("name", "page_view"))[:40], path=str(e.get("path", ""))[:200], method="BEACON",
                          status=0, actor_type="user", ip_trunc=truncate_ip(ip), os=ua["os"], device=ua["device"], browser=ua["browser"],
                          latency_ms=0, **g))
    sid = upsert_session(db, request, body.events, uid, "user", body.model_dump(exclude={"events"}))
    db.commit()
    return {"accepted": len(body.events), "session_id": sid}




@router.get("/healthz", response_model=None)
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", response_model=None)
def readyz(db: Session = Depends(get_session)) -> dict[str, Any]:
    db.execute(text("select 1"))
    return {"database": "ok", "storage": storage().health(), "storage_backend": storage().name,
            "llm": "not configured (rules-only mode)", "queue": _queue_status()}


def _queue_status() -> str:
    import os
    if not os.getenv("CELERY_BROKER_URL"):
        return "in-process"
    try:
        import redis
        redis.Redis.from_url(os.environ["CELERY_BROKER_URL"], socket_timeout=2).ping()
        return "celery (redis ok)"
    except (ImportError, ValueError, RedisError, OSError) as e:  # no client, malformed URL, or broker down
        return f"celery (redis error: {type(e).__name__})"


# ------------------------------------------------------------------ i18n + announcements (public)
def _i18n_dir() -> Path:
    """EN/HI/TA strings live in web/public/i18n (shipped as web/out/i18n in the image); prefer the built copy when present."""
    import os
    from pathlib import Path

    from app.config import REPO_ROOT
    built = Path(os.getenv("WEB_OUT", str(REPO_ROOT / "web" / "out"))) / "i18n"
    return built if (built / "en.json").exists() else REPO_ROOT / "web" / "public" / "i18n"


_I18N_DIR = _i18n_dir()


@router.get("/i18n/{lang}", response_model=None)
def i18n(lang: str, db: Session = Depends(get_session)) -> Any:
    """Built-in strings for the language (fallback English), with admin overrides from content_strings applied."""
    import json

    from app.models import ContentString
    if lang not in ("en", "ta", "hi"):
        lang = "en"
    base = json.loads((_I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    for row in db.scalars(select(ContentString).where(ContentString.language == lang)):
        base[row.key] = row.text
    return base


@router.get("/announcements/active", response_model=None)
def active_announcements(project_id: str | None = None, db: Session = Depends(get_session)) -> list[dict[str, str]]:
    from app.models import Announcement, now
    t = now()
    out = []
    for a in db.scalars(select(Announcement).where(Announcement.active.is_(True))):
        st = a.starts_at.replace(tzinfo=t.tzinfo) if a.starts_at and a.starts_at.tzinfo is None else a.starts_at
        en = a.ends_at.replace(tzinfo=t.tzinfo) if a.ends_at and a.ends_at.tzinfo is None else a.ends_at
        if (st is None or st <= t) and (en is None or t < en) and (a.project_id is None or a.project_id == project_id):
            out.append({"id": a.id, "text": a.text, "tone": a.tone})
    return out
