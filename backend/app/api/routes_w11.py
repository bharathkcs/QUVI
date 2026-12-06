"""W11 gap endpoints: debarment list import and status (A2), per-source watch health (A6)."""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.agents.a2_vendor_trust.providers import load_debarment_csvs
from app.auth import roles
from app.conductor import workflow
from app.config import REPO_ROOT
from app.db import get_session
from app.deps import current_user
from app.models import User
from app.security.spreadsheet import csv_text

router = APIRouter(prefix="/api/v1")
log = logging.getLogger("pdesk.w11")
IMPORTED_NAME = re.compile(r"^imported_[0-9a-f]{12}\.csv$")

MAX_DEBARMENT_BYTES = 2 * 1024 * 1024
MAX_DEBARMENT_ROWS = 50_000
REQUIRED_COLUMNS = ("name", "source", "date")
OPTIONAL_COLUMNS = ("url", "gstin", "pan")


def debarment_dir() -> Path:
    d = Path(os.getenv("DEBARMENT_LISTS_DIR", "data/debarment"))
    return d if d.is_absolute() else REPO_ROOT / d


def validate_debarment_csv(data: bytes) -> list[dict[str, Any]]:
    """Rows with name, source and date; any other problem is a 422 that names the line."""
    if len(data) > MAX_DEBARMENT_BYTES:
        raise HTTPException(413, "The debarment list is larger than 2 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "The debarment list must be a UTF-8 CSV file.") from None
    reader = csv.DictReader(io.StringIO(text), restkey="_extra")
    missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise HTTPException(422, f"Missing column(s): {', '.join(missing)}. Required: name, source, date (optional: url, gstin, pan).")
    rows: list[dict[str, Any]] = []
    for i, r in enumerate(reader, start=2):
        if len(rows) >= MAX_DEBARMENT_ROWS:
            raise HTTPException(413, f"More than {MAX_DEBARMENT_ROWS} rows.")
        if "_extra" in r:
            raise HTTPException(422, f"Line {i}: too many columns.")
        if not any((v or "").strip() for v in r.values()):
            continue
        if not all((r.get(c) or "").strip() for c in REQUIRED_COLUMNS):
            raise HTTPException(422, f"Line {i}: name, source and date are all required.")
        rows.append({c: (r.get(c) or "").strip() for c in REQUIRED_COLUMNS + OPTIONAL_COLUMNS})
    if not rows:
        raise HTTPException(422, "The debarment list has no rows.")
    return rows


def debarment_status() -> dict[str, Any]:
    d = load_debarment_csvs(debarment_dir())
    if not d["entries"]:
        return {"status": "NOT_CHECKED", "entries": 0, "sources": [],
                "message": "No debarment list is loaded, so vendors are NOT checked against one. Import a CSV (name, source, date)."}
    return {"status": "LOADED", "entries": len(d["entries"]), "sources": d["source"].split("; "), "message": None}


@router.get("/debarment", response_model=None)
def get_debarment(user: User = Depends(current_user)) -> dict[str, Any]:
    return debarment_status()


def _require_admin(user: User) -> None:
    if not roles.is_admin(user.email):
        raise HTTPException(403, "Only an administrator can change the debarment list.")


def _imported_files(target: Path) -> list[str]:
    return sorted(p.name for p in target.glob("imported_*.csv")) if target.exists() else []


@router.post("/debarment/import", response_model=None)
async def import_debarment(file: UploadFile = File(...), replace: bool = False, user: User = Depends(current_user)) -> dict[str, Any]:
    """Admin only: the list is shared by every project. Imports add to earlier ones unless `replace=true`."""
    _require_admin(user)
    data = await file.read(MAX_DEBARMENT_BYTES + 1)
    rows = validate_debarment_csv(data)
    target = debarment_dir()
    target.mkdir(parents=True, exist_ok=True)
    cols = list(REQUIRED_COLUMNS + OPTIONAL_COLUMNS)
    text = csv_text(cols, ([r[c] for c in cols] for r in rows))
    path = target / f"imported_{hashlib.sha256(data).hexdigest()[:12]}.csv"
    fd, tmp = tempfile.mkstemp(dir=target, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)                                            # atomic: a reader never sees a half-written file
    if replace:
        for name in _imported_files(target):
            if name != path.name:
                (target / name).unlink(missing_ok=True)
    log.info("debarment import by %s: %d rows, file %s, replace=%s", user.email, len(rows), path.name, replace)
    return {"imported": len(rows), "file": path.name, "files": _imported_files(target), "replaced": replace} | debarment_status()


@router.delete("/debarment/import/{name}", response_model=None)
def delete_debarment_import(name: str, user: User = Depends(current_user)) -> dict[Any, Any]:
    _require_admin(user)
    if not IMPORTED_NAME.match(name):
        raise HTTPException(422, "Not an imported debarment file name.")
    path = debarment_dir() / name
    if not path.exists():
        raise HTTPException(404, "No such imported debarment file.")
    path.unlink()
    log.info("debarment import %s deleted by %s", name, user.email)
    return {"deleted": name, "files": _imported_files(debarment_dir())} | debarment_status()


@router.get("/watch/sources/health", response_model=None)
def watch_source_health(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    """Per news source: last success, last error and failure streak. A failing source is never silent.
    Error text is sanitised (class and short reason, no URLs); detail is in server logs."""
    sources = workflow.source_health(db)
    return {"sources": sources, "any_failing": any(not s.get("ok", True) for s in sources)}
