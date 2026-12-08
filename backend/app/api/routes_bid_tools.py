"""Step 3: bulk add bids. For each dropped file, suggest the supplier name from its letterhead (with the page and line it
was read from) so the user only confirms the list; the files are then uploaded one by one as background jobs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.agents.a1_intake.files import UploadRejected, check_files
from app.agents.a3_bid_leveling.extract import vendor_name
from app.agents.stateless import parse_upload
from app.api.common import own_package
from app.db import get_session
from app.deps import current_user
from app.models import User

router = APIRouter(prefix="/api/v1")
MAX_FILES = 20
NOT_READ = "QUVI cannot read this file type. Bids must be PDF or Excel (.xlsx)."


def _where(doc: Any, name: str) -> dict[str, Any] | None:
    for ln in doc.clean_lines()[:60]:
        if name in ln.text:
            return {"page": ln.page, "line": ln.n, "text": ln.text[:200]}
    return None


def suggest_one(name: str, data: bytes) -> dict[str, Any]:
    """{filename, vendor_name or None, source {page, line, text} or None, error or None}. Never guesses: no name found
    in the document -> None, and the user types it."""
    out: dict[str, Any] = {"filename": name, "vendor_name": None, "source": None, "error": None}
    try:
        safe = check_files([(name, data)])
    except UploadRejected as e:
        return out | {"error": str(e)}
    if len(safe) != 1 or safe[0].kind not in ("pdf", "xlsx"):
        return out | {"error": NOT_READ}
    try:
        doc = parse_upload(name, data, safe[0].kind)
    except (ValueError, OSError, RuntimeError) as e:   # PdfRejected / XlsxRejected are ValueErrors with a plain message
        return out | {"error": f"Could not read this file: {e}"[:300]}
    found = vendor_name(doc)
    if not found or found == getattr(doc, "filename", name) or found == name:
        return out
    return out | {"vendor_name": found, "source": _where(doc, found)}


@router.post("/packages/{package_id}/bids/suggest-name", response_model=None)
async def suggest_names(package_id: str, files: list[UploadFile] = File(...), user: User = Depends(current_user),
                        db: Session = Depends(get_session)) -> list[dict[str, Any]]:
    own_package(db, user, package_id)
    blobs = [(f.filename or "bid", await f.read()) for f in files[:MAX_FILES]]
    return [await run_in_threadpool(suggest_one, n, d) for n, d in blobs]
