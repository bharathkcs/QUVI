"""HANDOFF 2.B: "Try the sample project" in about a second instead of 7-20 s.

Running every agent on the sample documents takes 7-20 s. The result does not depend on who asks, so it is built once
per (mode, code + sample-data fingerprint, day) into a separate SQLite file under STORAGE_DIR/demo_templates, in a
background thread at server start (so it never holds the main database's write lock while people sign in). A click
then copies the template's rows into the caller's project with fresh ids: a short insert transaction.

The copy is generic: every table that is not global (users, admin, analytics, ML registry...) is walked from the
project row through any column ending in `_id`; each copied row gets a new id and every exact 32-hex id inside strings
and JSON is rewritten through the same map. Passport events are re-added through the ORM so the X-06 hash chain is
extended in the target database. Single-column unique values that would collide are re-derived per copy.
If anything here fails the caller falls back to running the pipeline directly (the old path)."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import date
from pathlib import Path
from typing import Any, cast

from sqlalchemy import Engine, Table, create_engine, insert, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import REPO_ROOT, get_settings
from app.db import install_sqlite_pragmas
from app.models import Base, PassportEvent, Project, User, new_id, now

log = logging.getLogger("pdesk.demo")
TEMPLATE_EMAIL = "demo-template@system.invalid"
# Global or per-person tables: never copied. chunks are rebuilt by the Ask index after the copy.
GLOBAL_TABLES = frozenset({
    "users", "secrets", "integrations", "settings", "config_entries", "config_history", "content_strings",
    "content_templates", "announcements", "nav_items", "audit_log", "usage_events", "analytics_sessions",
    "admin_access_log", "admin_sessions", "geo_points", "ml_models", "llm_calls", "corrections", "watch_events",
    "outbox", "ask_sessions", "ask_messages", "project_members", "chunks", "projects", "passport_events",
})
_ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
_IN_CHUNK = 400
_ROWS_CACHE_MAX = 4
# Stored files are immutable and shared: copies keep pointing at the template's bytes (never rewritten, never deleted).
KEEP_COLUMNS = frozenset({"storage_key"})
_LOCKS: dict[str, threading.Lock] = {"recorded": threading.Lock(), "live": threading.Lock()}
_CODE_FP: str | None = None


def enabled() -> bool:
    """DEMO_TEMPLATE=off keeps the direct path (the unit-test suite sets it: tests patch agents per test)."""
    return os.getenv("DEMO_TEMPLATE", "on").lower() not in ("off", "0", "false")


def _code_fingerprint() -> str:
    """Hash of the backend code, the sample documents and the recorded replays: a change to any rebuilds the template."""
    global _CODE_FP
    if _CODE_FP is None:
        h = hashlib.sha256()
        roots = [REPO_ROOT / "backend" / "app", REPO_ROOT / "sample_docs", REPO_ROOT / "data" / "replays"]
        for root in roots:
            for p in sorted(root.rglob("*")) if root.is_dir() else []:
                if p.is_file() and p.suffix in (".py", ".pdf", ".json", ".yaml", ".md", ".csv", ".xlsx", ".jsonl"):
                    h.update(str(p.relative_to(REPO_ROOT)).encode())
                    h.update(p.read_bytes())
        _CODE_FP = h.hexdigest()
    return _CODE_FP


def _template_path(mode: str, llm_mode: str) -> Path:
    key = hashlib.sha256(f"{_code_fingerprint()}|{mode}|{llm_mode}|{date.today().isoformat()}".encode()).hexdigest()[:20]
    return get_settings().storage_dir / "demo_templates" / f"{mode}-{key}.db"


def _engine(path: Path) -> Engine:
    url = f"sqlite:///{path.as_posix()}"
    eng = create_engine(url, future=True)
    install_sqlite_pragmas(eng, url)
    return eng


def _llm_context(mode: str) -> Any:
    from app.api.routes_proof import _replay_state
    from app.llm import router as llm
    use_replay = mode == "recorded" and _replay_state()["available"]
    return llm.mode_override("replay") if use_replay else nullcontext()


def _current_llm_mode(mode: str) -> str:
    from app.llm import router as llm
    with _llm_context(mode):
        return str(llm.mode())


def _build(mode: str, path: Path) -> None:
    """Run the real pipeline once into a fresh SQLite file; written to a temp name and renamed when complete."""
    from app import services
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    eng = _engine(tmp)
    try:
        Base.metadata.create_all(eng)
        with sessionmaker(eng, expire_on_commit=False)() as db, _llm_context(mode):
            owner = User(email=TEMPLATE_EMAIL, name="Demo template", status="blocked")
            db.add(owner)
            db.flush()
            proj = services.load_demo_project(db, owner)
            db.commit()
            (path.with_suffix(".json")).write_text(json.dumps({"project_id": proj.id}), encoding="utf-8")
    finally:
        eng.dispose()
    os.replace(tmp, path)


def ensure(mode: str) -> tuple[Path, str] | None:
    """The ready template for this mode (building it now if needed); None when it cannot be built."""
    path = _template_path(mode, _current_llm_mode(mode))
    with _LOCKS[mode]:
        if not path.is_file():
            log.info("building the %s demo template", mode)
            _build(mode, path)
            _prune(path)
    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    return path, str(meta["project_id"])


def _prune(keep: Path) -> None:
    """Old templates (code changed, or another day) are only a cache: remove them."""
    mode = keep.name.split("-", 1)[0]
    for p in keep.parent.glob(f"{mode}-*"):
        if p.stem != keep.stem and not p.name.endswith(".tmp"):
            try:
                p.unlink()
            except OSError:
                log.info("could not remove old demo template %s (in use?)", p)


def prewarm() -> threading.Thread | None:
    """Build the recorded-run template in the background at server start (DEMO_PREWARM=off to skip). "Run live" always
    runs the pipeline for real, so it has no template."""
    if not enabled() or os.getenv("DEMO_PREWARM", "on").lower() in ("off", "0", "false"):
        return None

    def run() -> None:
        for mode in ("recorded",):
            try:
                ensure(mode)
            except Exception:  # boundary: a failed prewarm only means the first click builds it (logged)
                log.exception("demo template prewarm failed for %s", mode)
    t = threading.Thread(target=run, name="demo-template-prewarm", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ copy
def _tables() -> list[Table]:
    return [t for t in Base.metadata.sorted_tables if t.name not in GLOBAL_TABLES and "id" in t.c]


def _link_columns(t: Table) -> list[Any]:
    return [c for c in t.columns if c.name != "id" and (c.name.endswith("_id") or c.foreign_keys)]


def _select_in(conn: Any, t: Table, col: Any, ids: list[str]) -> Iterator[dict[str, Any]]:
    for i in range(0, len(ids), _IN_CHUNK):
        yield from (dict(r) for r in conn.execute(select(t).where(col.in_(ids[i:i + _IN_CHUNK]))).mappings())


def _collect(conn: Any, project_id: str) -> dict[str, dict[str, dict[str, Any]]]:
    """Every row reachable from the project through `*_id` columns, by table then id (fixpoint)."""
    rows: dict[str, dict[str, dict[str, Any]]] = {t.name: {} for t in _tables()}
    ids, frontier = {project_id}, [project_id]
    while frontier:
        found: list[str] = []
        for t in _tables():
            for col in _link_columns(t):
                for r in _select_in(conn, t, col, frontier):
                    if r["id"] not in rows[t.name]:
                        rows[t.name][r["id"]] = r
                        found.append(r["id"])
        frontier = [i for i in found if i not in ids]
        ids.update(frontier)
    return rows


def _remap(value: Any, idmap: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _ID.sub(lambda m: idmap.get(m.group(0), m.group(0)), value)
    if isinstance(value, list):
        return [_remap(v, idmap) for v in value]
    if isinstance(value, dict):
        return {_remap(k, idmap): _remap(v, idmap) for k, v in value.items()}
    return value


def _remap_row(row: dict[str, Any], idmap: dict[str, str]) -> dict[str, Any]:
    return {k: (v if k in KEEP_COLUMNS else _remap(v, idmap)) for k, v in row.items()}


def _unique_fix(t: Table, orig: dict[str, Any], row: dict[str, Any], salt: str) -> dict[str, Any]:
    """A single-column unique value that the id rewrite did not change would collide with the template's other copies."""
    out = dict(row)
    for c in t.columns:
        if c.unique and c.name != "id" and isinstance(out.get(c.name), str) and out[c.name] == orig.get(c.name):
            length = getattr(c.type, "length", None) or 64
            out[c.name] = hashlib.sha256(f"{out[c.name]}|{salt}".encode()).hexdigest()[:length]
    return out


def _passport_rows(conn: Any, project_id: str) -> list[dict[str, Any]]:
    t = PassportEvent.__table__
    q = select(t).where(t.c.project_id == project_id).order_by(t.c.created_at, t.c.id)
    return [dict(r) for r in conn.execute(q).mappings()]


@contextmanager
def _template_conn(path: Path) -> Iterator[Any]:
    eng = _engine(path)
    try:
        with eng.connect() as conn:
            yield conn
    finally:
        eng.dispose()


_ROWS_CACHE: dict[tuple[str, str], tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]], list[dict[str, Any]]]] = {}
_ROWS_LOCK = threading.Lock()


def _template_rows(path: Path, project_id: str) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]], list[dict[str, Any]]]:
    """The template's rows, read once per process: the file never changes after it is built (a new build gets a new
    name), and the walk costs about 0.25 s of small queries. Callers only read the dicts (every copy remaps into new ones)."""
    key = (str(path), project_id)
    with _ROWS_LOCK:
        hit = _ROWS_CACHE.get(key)
    if hit is not None:
        return hit
    with _template_conn(path) as conn:
        proj_row = dict(conn.execute(select(Project.__table__).where(Project.__table__.c.id == project_id)).mappings().one())
        loaded = (proj_row, _collect(conn, project_id), _passport_rows(conn, project_id))
    with _ROWS_LOCK:
        if len(_ROWS_CACHE) >= _ROWS_CACHE_MAX:
            _ROWS_CACHE.clear()
        _ROWS_CACHE[key] = loaded
    return loaded


def clone(db: Session, user: User, path: Path, template_project_id: str) -> Project:
    """Copy the template project into `db` for `user`; the caller commits."""
    proj_row, rows, events = _template_rows(path, template_project_id)
    idmap = {template_project_id: new_id()}
    idmap.update({rid: new_id() for by_id in rows.values() for rid in by_id})
    idmap.update({e["id"]: new_id() for e in events})
    salt = idmap[template_project_id]
    db.execute(insert(cast(Table, Project.__table__)), [{**_remap(proj_row, idmap), "created_by": user.id, "created_at": now()}])
    for t in _tables():
        batch = [_unique_fix(t, r, _remap_row(r, idmap), salt) for r in rows[t.name].values()]
        if batch:
            db.execute(insert(t), batch)
    for e in events:  # through the ORM: the before_flush hook chains them onto this database's passport tail
        db.add(PassportEvent(**{k: v for k, v in _remap(e, idmap).items() if k not in ("hash", "prev_hash")}))
    db.flush()
    proj = db.get(Project, salt)
    if proj is None:
        raise LookupError("the copied demo project was not found after insert")
    from app.persist import ensure_owner
    ensure_owner(db, proj)
    return proj
