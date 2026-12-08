from __future__ import annotations
from collections.abc import AsyncIterator, MutableMapping
from typing import TYPE_CHECKING
from typing import Any

import asyncio
import re
import logging
import os
import threading
import time
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadData
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from starlette.background import BackgroundTasks
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import jobs, runtime_config
from app.analytics import client_ip, parse_ua, place, redact, truncate_ip
from app.api import routes_admin, routes_agents, routes_core, routes_corrections, routes_items, routes_packages
from app.config import REPO_ROOT, get_settings
from app.db import get_engine, init_db
from app.logctx import JsonFormatter, configure_app_loggers
from app.models import UsageEvent

log = logging.getLogger("pdesk")


class JsonLog(JsonFormatter):
    """NFR-09: one JSON object per line, with request_id / run_id when present; W7: PII and secrets scrubbed,
    the admin token redacted from paths (AC-AD-02), tracebacks kept (scrubbed)."""

    def __init__(self) -> None:
        super().__init__(redactors=(redact,))


if os.getenv("LOG_FORMAT", "json") == "json":
    from app.logctx import RequestIdFilter
    _h = logging.StreamHandler()
    _h.setFormatter(JsonLog())
    _h.addFilter(RequestIdFilter())                          # R-06: request id on every line of a request
    for _name in ("llm", "outbox", "app"):
        _lg = logging.getLogger(_name)
        if not _lg.handlers:
            _lg.addHandler(_h)
            _lg.propagate = False
    logging.getLogger("pdesk").handlers = [_h]
    logging.getLogger("pdesk").propagate = False
configure_app_loggers(get_settings())                        # W7: INFO in production, DEBUG in development, LOG_LEVEL wins
reqlog = logging.getLogger("pdesk.request")
# Next.js static export (web/, `make web-build`): the only UI (the old frontend/ SPA is retired).
WEB_OUT = Path(os.getenv("WEB_OUT", str(REPO_ROOT / "web" / "out")))
USE_WEB = (WEB_OUT / "index.html").exists()
NOT_BUILT = "<!doctype html><title>QUVI</title><p>The web UI is not built. Run <code>make web-build</code>.</p>"


class _RedactAccessLog(logging.Filter):
    """AC-AD-02: uvicorn access logs never show the admin token."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.args = tuple(redact(a) if isinstance(a, str) else a for a in (record.args or ()))
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactAccessLog())


_last_mail = 0.0


def poll_mail(db: Any) -> None:
    """A1 email pipeline: poll connected IMAP mailboxes (read-only) every agents.A1.poll_seconds."""
    global _last_mail
    if time.time() - _last_mail < int(runtime_config.get(db, "agents.A1.poll_seconds")) or runtime_config.agent_mode(db, "A1") != "enabled" \
            or not runtime_config.get(db, "features.email_intake"):
        return
    _last_mail = time.time()
    poll_mailboxes(db)


def poll_mailboxes(db: Any) -> int:
    """One pass over every connected mailbox (IMAP, Gmail, Outlook). Returns messages read (app/agents/a1_intake/inbox.py)."""
    from app.agents.a1_intake.inbox import poll_mailboxes as poll
    return poll(db)


def run_watch_once(db: Any, clock: Any = time.monotonic) -> int:
    """One Global Watch pass over the live projects, stopped once it has used agents.A6.max_run_seconds (default 60 s).
    Returns how many projects were checked; the rest wait for the next run (owner 2026-12-08: about 1 minute a day)."""
    from app.conductor import workflow
    from app.models import Project

    budget = int(runtime_config.get(db, "agents.A6.max_run_seconds"))
    start, done = clock(), 0
    for p in db.query(Project).filter(Project.archived.is_(False)).all():
        if clock() - start >= budget:
            log.warning("global watch stopped after %ss; %s project(s) checked, the rest wait for the next run", budget, done)
            break
        workflow.on_watch_poll(db, p)
        done += 1
    db.commit()
    return done


async def scheduler() -> None:
    """Beat (spec 8.4): deadlines every minute, Global Watch once a day (A6 poll interval, at most A6 max_run_seconds),
    risk refresh daily at 06:00."""
    from app.conductor import workflow

    last_watch, last_daily = 0.0, None
    Session = sessionmaker(get_engine(), expire_on_commit=False)
    while True:
        try:
            with Session() as db:
                workflow.tick(db)
                if time.time() - last_watch >= 60 * int(runtime_config.get(db, "agents.A6.poll_minutes")):
                    run_watch_once(db)
                    last_watch = time.time()
                poll_mail(db)
                lt = time.localtime()
                if lt.tm_hour == 6 and last_daily != lt.tm_yday:
                    workflow.daily_tick(db)  # once per local date (marker row), safe with Celery beat too
                    last_daily = lt.tm_yday
                workflow.maybe_send_digests(db)  # Monday 08:00 project-local, once per ISO week (UJ-15)
        except Exception:
            log.exception("scheduler tick failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from app.config import validate_startup

    validate_startup()  # section 18: refuse to start in production when a required variable is missing
    init_db()
    from app.auth.schema import ensure_user_auth_columns

    ensure_user_auth_columns(get_engine())  # W1: older local SQLite files gain the login columns (additive)
    from app.persist import seed_geo_points

    with sessionmaker(get_engine(), expire_on_commit=False)() as _db:
        seed_geo_points(_db)
        _db.commit()
    from app.conductor import events

    events.start_listener()
    from app import demo_template

    from app import warmup

    warmup.start()  # Speed: sklearn/scipy/onnxruntime import in the background, not on the first click
    demo_template.prewarm()  # Speed: the sample project is copied, not rebuilt, when someone clicks
    from app import jobs

    jobs.recover()  # TRACK03 Step 1: jobs a crash left running are re-queued and finished once
    # with Celery beat running, the in-process scheduler stays off (SCHEDULER=off)
    task = asyncio.create_task(scheduler()) if os.getenv("SCHEDULER", "on") == "on" else None
    yield
    if task:  # W9 graceful shutdown: stop the scheduler, then release pooled connections
        task.cancel()
    get_engine().dispose()


app = FastAPI(title="QUVI API", version="1.0.0", lifespan=lifespan)
from app.auth.csrf import CsrfOriginMiddleware  # noqa: E402  # W1 / ADR 0008: refuse cross-site state-changing requests

app.add_middleware(CsrfOriginMiddleware)

FEATURE_ROUTES = [
    ("/api/v1/ask", "features.ask_why"),
    ("/api/v1/portal", "features.bid_links"),
    ("/b/", "features.bid_links"),
    ("/api/v1/intake", "features.email_intake"),
    ("/api/v1/watch", "features.global_watch"),
    ("/api/v1/alerts", "features.global_watch"),
    ("/api/v1/packages/", "features.packages"),
    ("/api/v1/items/", "features.items"),
    ("/api/v1/demo/upload", "features.supplier_check"),
]
# Project-scoped lists of a module (console > Features): /api/v1/projects/<id>/packages, .../items, .../critical-path.
FEATURE_PATTERNS = [
    (re.compile(r"^/api/v1/projects/[^/]+/packages(?:/|$)"), "features.packages"),
    (re.compile(r"^/api/v1/projects/[^/]+/(?:items|critical-path)(?:/|$)"), "features.items"),
]
_FEATURE_OFF = {"type": "feature_disabled", "title": "This feature is turned off by your administrator.", "status": 403}


def _feature_off(db: Any, path: str) -> bool:
    if any(path.startswith(prefix) and not runtime_config.get(db, key) for prefix, key in FEATURE_ROUTES):  # AC-AD-04
        return True
    if any(rx.match(path) and not runtime_config.get(db, key) for rx, key in FEATURE_PATTERNS):
        return True
    return ("/alternatives" in path and not runtime_config.get(db, "features.alternatives")) or (
        path.endswith("/what-if") and not runtime_config.get(db, "features.what_if"))


PROBE_PATHS = frozenset({"/healthz", "/readyz", "/metrics"})
_PORTAL_TOKEN = re.compile(r"^/(?:b|api/v1/portal)/([A-Za-z0-9_\-]{16,})(?:/|$)")
PORTAL_RATE_PER_MIN = 30


def _gate_response(path: str, method: str) -> JSONResponse | None:
    """Feature switches and maintenance mode (AC-AD-04). Synchronous database reads: the middleware runs this in the
    threadpool so a slow or locked database never blocks the event loop (W13)."""
    Session = sessionmaker(get_engine(), expire_on_commit=False)
    with Session() as db:
        if _feature_off(db, path):
            return JSONResponse(_FEATURE_OFF, status_code=403)
        if (
            runtime_config.get(db, "maintenance.on")
            and method in ("POST", "PUT", "PATCH", "DELETE")
            and path.startswith("/api/v1/")
            and not path.startswith("/api/v1/admin")
        ):
            return JSONResponse({"type": "maintenance", "title": runtime_config.get(db, "maintenance.message"), "status": 503}, status_code=503)
    return None


def _cookie_uid(request: Request) -> str | None:
    """The signed-in user's id from the session cookie (no database read), or None."""
    raw = request.cookies.get("pd_uid")
    if not raw:
        return None
    try:
        from app.deps import _signer

        return str(_signer().loads(raw).partition(":")[0]) or None
    except (BadData, AttributeError):  # tampered/expired cookie, or a payload that is not "uid:epoch"
        return None


_PROJECT_IN_PATH = re.compile(r"^/api/v1/projects/([A-Za-z0-9_-]{1,32})(?:/|$)")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _request_project(request: Request, path: str) -> str | None:
    """The project a request is about (path or ?project_id=), validated; used only to attribute AI calls."""
    m = _PROJECT_IN_PATH.match(path)
    pid = m.group(1) if m else request.query_params.get("project_id")
    return pid if pid and _SAFE_ID.match(pid) else None


PENDING_USAGE_MAX = 500                   # usage rows kept in memory while a job holds the SQLite write lock
_PENDING_USAGE: list[dict[str, Any]] = []
_PENDING_LOCK = threading.Lock()


def _queue_usage(row: dict[str, Any]) -> None:
    with _PENDING_LOCK:
        if len(_PENDING_USAGE) < PENDING_USAGE_MAX:
            _PENDING_USAGE.append(row)


def _take_pending_usage() -> list[dict[str, Any]]:
    with _PENDING_LOCK:
        rows = list(_PENDING_USAGE)
        _PENDING_USAGE.clear()
    return rows


def _usage_row(request: Request, path: str, status: int, latency_ms: int) -> dict[str, Any]:
    ua, ip = parse_ua(request.headers.get("user-agent", "")), client_ip(request)
    actor = ("admin" if path.startswith("/api/v1/admin") or path.startswith(f"/{routes_admin.PREFIX}/")
             else "vendor" if path.startswith(("/api/v1/portal", "/b/")) else "user")
    return {"user_id": _cookie_uid(request), "path": redact(path)[:200], "method": request.method, "status": status,
            "actor_type": actor, "ip_trunc": truncate_ip(ip), "os": ua["os"], "device": ua["device"], "browser": ua["browser"],
            "latency_ms": latency_ms, **place(ip)}


def _record_usage(request: Request, path: str, status: int, latency_ms: int) -> None:
    """One usage_events row per API request (analytics). A database write: the middleware attaches it to the response as
    a background task (run in the threadpool after the body is sent), so waiting for the SQLite write lock neither stalls
    the event loop nor delays the response the user is waiting for (W13). While a background job holds the SQLite write
    lock the row is kept in memory and written with the next request after the job, so nothing waits on the lock."""
    if path.endswith("/events/stream"):
        return
    from app.api.routes_admin_observe import PROBE_HEADER, PROBE_TOKEN
    if request.headers.get(PROBE_HEADER) == PROBE_TOKEN:  # the console's own status checks are not usage
        return
    Session = sessionmaker(get_engine(), expire_on_commit=False)
    try:
        row = _usage_row(request, path, status, latency_ms)
        if jobs.writer_busy():
            _queue_usage(row)
            return
        with Session() as db:
            if runtime_config.get(db, "features.analytics"):
                for r in [*_take_pending_usage(), row]:
                    db.add(UsageEvent(**r))
                db.commit()
    except Exception:
        log.exception("usage logging failed")


@app.middleware("http")
async def platform(request: Request, call_next: Any) -> Any:
    path = request.url.path
    if path in PROBE_PATHS:  # W9: probes never wait on feature-flag/analytics database work
        return await call_next(request)
    t0 = time.perf_counter()
    m = _PORTAL_TOKEN.match(path)
    if m:  # 12.8: bid links, 30 requests/min per token and IP
        from app import ratelimit

        ok, retry = ratelimit.hit(f"portal:{ratelimit.token_key(m.group(1))}:{truncate_ip(client_ip(request))}", PORTAL_RATE_PER_MIN)
        if not ok:
            return JSONResponse(
                {"type": "rate_limited", "title": "Too many requests on this bid link. Please wait a minute.", "status": 429},
                status_code=429,
                media_type="application/problem+json",
                headers={"Retry-After": str(retry)},
            )
    gate = await run_in_threadpool(_gate_response, path, request.method)
    if gate is not None:
        return gate
    from app.logctx import accept_request_id, reset_request_actor, reset_request_id, set_request_actor, set_request_id

    rid = accept_request_id(request.headers.get("x-request-id"))
    _rid_token = set_request_id(rid)
    _actor_token = set_request_actor(_cookie_uid(request), _request_project(request, path)) if path.startswith("/api/") else None
    try:
        resp = await call_next(request)
    finally:
        reset_request_id(_rid_token)
        if _actor_token is not None:
            reset_request_actor(_actor_token)
    resp.headers["X-Request-ID"] = rid
    if path.startswith("/api/") and not path.endswith("/events/stream"):
        reqlog.info(
            "request",
            extra={
                "request_id": rid,
                "method": request.method,
                "path": redact(path),
                "status": resp.status_code,
                "ms": int((time.perf_counter() - t0) * 1000),
            },
        )
    if path.startswith("/api/") or path.startswith("/b/") or path.startswith(f"/{routes_admin.PREFIX}/"):
        tasks = BackgroundTasks()
        if resp.background is not None:                       # keep a task the route itself attached
            tasks.tasks.append(resp.background)
        tasks.add_task(_record_usage, request, path, resp.status_code, int((time.perf_counter() - t0) * 1000))
        resp.background = tasks
    return resp


BUSY_TITLE = "QUVI is finishing a long step (for example opening and comparing bids). Please try again in a minute."
BUSY_RETRY_S = 30


@app.exception_handler(OperationalError)
async def _database_busy(request: Request, exc: OperationalError) -> JSONResponse:
    """SQLite allows one writer at a time; a write that waited the full busy timeout behind a long job gets a plain
    'try again' (503 + Retry-After), not an internal error. Any other database error is still a 500."""
    if "locked" not in str(exc.orig).lower() and "busy" not in str(exc.orig).lower():
        log.error("database error on %s", request.url.path, exc_info=exc)
        return JSONResponse({"type": "server_error", "title": "Something went wrong. Please try again.", "status": 500},
                            status_code=500, media_type="application/problem+json")
    log.warning("database busy on %s", request.url.path)
    return JSONResponse({"type": "busy", "title": BUSY_TITLE, "status": 503}, status_code=503,
                        media_type="application/problem+json", headers={"Retry-After": str(BUSY_RETRY_S)})


@app.exception_handler(StarletteHTTPException)
async def problem(request: Request, exc: StarletteHTTPException) -> HTMLResponse | JSONResponse:
    """RFC 9457 problem+json for the API; the plain 404 page elsewhere (same bytes as a wrong admin token)."""
    if not request.url.path.startswith("/api/"):
        if exc.status_code == 404:
            return routes_admin.not_found()
    if request.url.path.startswith("/api/v1/admin") and exc.status_code == 404 and exc.detail == "Not found":
        return routes_admin.not_found()
    detail = exc.detail if isinstance(exc.detail, str) else None
    body = {"type": "about:blank", "title": detail or "Error", "status": exc.status_code, "detail": detail}
    if not isinstance(exc.detail, str):
        body["errors"] = exc.detail
    return JSONResponse(body, status_code=exc.status_code, media_type="application/problem+json")


@app.exception_handler(RequestValidationError)
async def validation(request: Request, exc: RequestValidationError) -> JSONResponse:
    errs = [{"field": ".".join(str(x) for x in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(
        {"type": "validation_error", "title": "Please check the highlighted fields.", "status": 422, "errors": errs},
        status_code=422,
        media_type="application/problem+json",
    )


for r in (routes_core, routes_packages, routes_items, routes_agents, routes_corrections):
    app.include_router(r.router)
from app.api import routes_trust  # noqa: E402  # X-01/X-03/X-06 (after routes_packages: /decisions/pending wins over /decisions/{id})

app.include_router(routes_trust.router)
from app.api import routes_schedule  # noqa: E402  # A7-03: GET /projects/{id}/critical-path

app.include_router(routes_schedule.router)
from app.api import routes_w11  # noqa: E402  # W11: debarment import, per-source watch health

app.include_router(routes_w11.router)
from app.api import routes_vendor_history  # noqa: E402  # W5: delivery-history CSV import, mark delivered

app.include_router(routes_vendor_history.router)
from app.api import routes_import  # noqa: E402  # workstream A: CSV/XLSX importers (RFQs, bids, POs, vendors, debarment)
app.include_router(routes_import.router)
from app.api import routes_proof  # noqa: E402  # plan section 10: answer, waterfall, page image, clauses, proof, demo load

app.include_router(routes_proof.router)
from app.api import routes_boot  # noqa: E402  # Speed: GET /bootstrap (config + session + strings + projects in one call)

app.include_router(routes_boot.router)
from app.api import routes_jobs  # noqa: E402  # TRACK03 Step 1: GET /jobs/{id}, /projects/{id}/jobs

app.include_router(routes_jobs.router)
from app.api import routes_inbox  # noqa: E402  # TRACK03 Step 2: Intake inbox

app.include_router(routes_inbox.router)
from app.api import routes_gmail  # noqa: E402  # Connect your Gmail (consent, status); admin console switches it on

app.include_router(routes_gmail.router)
from app.api import routes_bid_tools  # noqa: E402  # TRACK03 Step 3: bulk add bids (suggest supplier names)

app.include_router(routes_bid_tools.router)
from app.api import routes_stateless  # noqa: E402  # TRACK03 Step 5: stateless specialist tools (REST twins of the MCP tools)
app.include_router(routes_stateless.router)
from app.api import routes_tracking  # noqa: E402  # TRACK03 Step 10: Update ETA on an item
app.include_router(routes_tracking.router)
from app.api import routes_scenarios  # noqa: E402  # user-created alerts and what-if scenarios (project-scoped)
app.include_router(routes_scenarios.router)
app.include_router(routes_admin.router)
app.include_router(routes_admin.api)
# W9: /healthz, /readyz, /metrics (flagged), request metrics, error-tracking hook
from app import observability  # noqa: E402

observability.install(app)
from app import security  # noqa: E402  # W8: security headers + CSP, locked CORS, rate limits (ask/upload), body-size cap

if TYPE_CHECKING:
    from fastapi import Response

security.install(app)
from starlette.middleware.gzip import GZipMiddleware  # noqa: E402

# W13: compress text responses (the static JS/CSS/HTML of the web export, JSON). Added last, so it is the outermost
# layer: the security-headers middleware still sees plain HTML when it hashes the inline scripts for the CSP.
# Server-sent events are never buffered: Starlette excludes text/event-stream from compression by default.
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/health", include_in_schema=False, response_model=None)
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/b/{token}", include_in_schema=False, response_model=None)
def vendor_portal(token: str) -> FileResponse | HTMLResponse:
    headers = {"Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}
    page = WEB_OUT / "portal" / "index.html"
    if not page.exists():
        return HTMLResponse(NOT_BUILT, status_code=503, headers=headers)
    return FileResponse(page, headers=headers)


@app.get("/privacy", include_in_schema=False, response_model=None)
def privacy() -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><title>Privacy</title><h1>Privacy notice</h1><p>QUVI stores your name and email to keep "
        "your projects separate, and records how the product is used (pages, device, approximate location, truncated "
        "IP) to improve it. No third-party trackers or advertising cookies are used.</p>"
    )


@app.get("/", include_in_schema=False, response_model=None)
def index() -> FileResponse | HTMLResponse:
    if not USE_WEB:
        return HTMLResponse(NOT_BUILT, status_code=503)
    return FileResponse(WEB_OUT / "index.html")


def rsc_alias(path: str) -> str | None:
    """Next.js 16 static export writes route payloads as `__next.<seg>/<rest>.txt` but the client requests the flat name
    `__next.<seg>.<rest>.txt`. Map the flat name to the nested file so client-side navigation works instead of falling
    back to a full page load. Returns None for anything else; empty segments (e.g. from "..") are refused."""
    head, _, name = path.replace("\\", "/").rpartition("/")
    if not (name.startswith("__next.") and name.endswith(".txt")):
        return None
    parts = name[len("__next.") : -len(".txt")].split(".")
    if len(parts) < 2 or any(not p for p in parts):
        return None
    nested = "/".join([f"__next.{parts[0]}", *parts[1:]]) + ".txt"
    return f"{head}/{nested}" if head else nested


_LONG_CACHE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".avif", ".svg", ".ico", ".gif", ".woff", ".woff2", ".json")
STATIC_ASSET_MAX_AGE_S = 86400


def static_cache_control(path: str) -> str:
    """HTML and other app shell files revalidate every time (the ETag makes that a cheap 304); images, fonts and the
    i18n JSON may be reused for a day. Content-hashed `_next/static` files are handled separately (immutable)."""
    p = path.lower().split("?", 1)[0]
    if p.endswith(_LONG_CACHE_SUFFIXES) and not p.endswith(".txt"):
        return f"public, max-age={STATIC_ASSET_MAX_AGE_S}"
    return "no-cache"


class _WebFiles(StaticFiles):
    """Unknown paths answer with the same bytes as a wrong console token (AC-AD-01)."""

    async def get_response(self, path: str, scope: MutableMapping[str, Any]) -> Response:
        from starlette.exceptions import HTTPException as StarletteHTTPException
        from app.api.routes_admin import not_found

        if path.strip("/").split("/", 1)[0].lower() == "admin":  # the console page is served only at /console (admin sign-in needed)
            return not_found()
        try:
            r = await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code != 404:
                raise
            r = None
        if r is None or r.status_code == 404:
            alias = rsc_alias(path)
            if alias:
                try:
                    r = await super().get_response(alias, scope)
                except StarletteHTTPException:
                    r = None
            if r is None or r.status_code == 404:
                if path.replace("\\", "/").startswith("api/"):  # unknown API path: JSON like other API errors
                    return JSONResponse({"type": "about:blank", "title": "Not found", "status": 404, "detail": "Not found"},
                                        status_code=404, media_type="application/problem+json")
                return not_found()
        if path.replace("\\", "/").startswith("_next/static/") and r.status_code == 200:   # content-hashed names: cache a year
            r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif r.status_code == 200 and "cache-control" not in r.headers:
            r.headers["Cache-Control"] = static_cache_control(path)
        return r


if USE_WEB:  # mounted last so API, admin and portal routes win; html=True serves /items/ → items/index.html
    app.mount("/", _WebFiles(directory=WEB_OUT, html=True), name="web")
