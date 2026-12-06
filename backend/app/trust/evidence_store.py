"""Stored evidence (IMPROVEMENT_PLAN X-01, plan section 9 `evidence` table).

Every document citation in an agent envelope (`sources[]` with type "document") is written to `evidence`
with its page, quote, printed value, resolved value, bbox and verify status, and the source gets an
`evidence_id` (additive key) so `GET /api/v1/evidence/{id}` can show it and re-verify it.
"""
from __future__ import annotations
from typing import Any

import logging

from sqlalchemy.orm import Session

from app.models import AgentRun, EvidenceRow, new_id
from app.trust.text import parse_number

log = logging.getLogger("trust.evidence_store")


def _row_for(src: dict[str, Any], run_id: str) -> EvidenceRow:
    value_text = src.get("value_text") or None
    value = parse_number(value_text) if value_text else None
    status = src.get("verify_status") or ("VERIFIED" if src.get("verified") else "UNVERIFIED")
    return EvidenceRow(id=new_id(), doc_id=src.get("document_id"), page=src.get("page"), quote=src.get("quote") or "",
                       value_text=value_text, value=float(value) if value is not None else None, unit=src.get("unit"),
                       bbox_json=list(src["bbox"]) if src.get("bbox") else None, source=src.get("source") or "text",
                       ocr_conf=src.get("ocr_confidence"), verify_status=status, run_id=run_id)


def store_run_evidence(db: Session, run: AgentRun) -> list[str]:
    """Write evidence rows for a run's document sources. Never raises: the run itself must not be lost."""
    env = run.envelope or {}
    sources = env.get("sources") or []
    if not any(s.get("type") == "document" and s.get("quote") for s in sources):
        return []
    try:
        with db.begin_nested():
            ids, out = [], []
            for s in sources:
                if s.get("type") == "document" and s.get("quote") and not s.get("evidence_id"):
                    row = _row_for(s, run.id)
                    db.add(row)
                    ids.append(row.id)
                    s = {**s, "evidence_id": row.id}
                out.append(s)
            db.flush()
        run.envelope = {**env, "sources": out}                  # new dict: the JSON column sees the change
        return ids
    except Exception:
        log.exception("could not store evidence for run %s", run.id)
        return []


def evidence_out(row: EvidenceRow) -> dict[str, Any]:
    return {"id": row.id, "doc_id": row.doc_id, "page": row.page, "quote": row.quote, "value_text": row.value_text,
            "value": row.value, "unit": row.unit, "bbox": row.bbox_json, "source": row.source, "ocr_confidence": row.ocr_conf,
            "verify_status": row.verify_status, "verified": row.verify_status == "VERIFIED", "run_id": row.run_id,
            "created_at": row.created_at}
