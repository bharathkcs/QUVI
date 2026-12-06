"""Trust records (IMPROVEMENT_PLAN section 10, additive): stored evidence (X-01), decision records with stale
status (X-03) and the hash-chained audit log check (X-06)."""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import own_project
from app.db import get_session
from app.deps import current_user
from app.models import AgentRun, Decision, Document, EvidenceRow, User
from app.trust import audit_chain
from app.trust import decisions as records
from app.trust.evidence_store import evidence_out

router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ X-01
def _reverify(db: Session, row: EvidenceRow, project_id: str) -> str | None:
    """Re-run the two-step verifier against the stored document, when it is still there."""
    if not row.doc_id or row.page is None:
        return None
    doc = db.scalar(select(Document).where(Document.project_id == project_id, Document.sha256.like(f"{row.doc_id}%"),
                                           Document.mime == "application/pdf").limit(1))
    if doc is None:
        return None
    from app import services
    from app.trust.evidence import Evidence, verify
    from app.trust.evidence import Source as EvidenceSource
    try:
        parsed = services.load_parsed(doc)
    except Exception:  # broad-except: PDF parser boundary (PyMuPDF raises FzErrorBase, not a stdlib type); verdict = not re-verified
        logging.getLogger("trust").warning("could not re-parse %s to re-verify evidence", doc.filename, exc_info=True)
        return None
    value = Decimal(str(row.value)) if row.value is not None else None
    ev = Evidence(row.doc_id, row.page, row.quote, row.value_text or "", value, row.unit,
                  tuple(row.bbox_json) if row.bbox_json else None, cast("EvidenceSource", row.source), row.ocr_conf)
    return verify(ev, parsed).value


@router.get("/evidence/{evidence_id}", response_model=None)
def get_evidence(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    row = db.get(EvidenceRow, evidence_id)
    run = db.get(AgentRun, row.run_id) if row is not None and row.run_id else None
    if row is None or run is None or run.project_id is None:
        raise HTTPException(404, "Evidence not found.")
    proj = own_project(db, user, run.project_id)
    return evidence_out(row) | {"agent": run.agent, "verify_status_now": _reverify(db, row, proj.id)}


# ------------------------------------------------------------------ X-03
def _decision_out(db: Session, d: Decision) -> dict[str, Any]:
    stale = records.check_stale(db, d)
    return {"id": d.id, "type": d.decision_type, "status": d.status, "stale": stale, "stale_reason": records.STALE_REASON if stale else None,
            "subject": d.subject, "chosen": d.chosen, "decided_by": d.decided_by, "inputs_hash": d.inputs_hash,
            "current_inputs_hash": records.current_hash(db, d), "rules_version": d.rules_version, "model_version": d.model_version,
            "records": records.records_of(db, d.id)}


def _own_decision(db: Session, user: User, decision_id: str) -> Decision:
    d = db.get(Decision, decision_id)
    if d is None:
        raise HTTPException(404, "Decision not found.")
    own_project(db, user, d.project_id)
    return d


@router.get("/decisions/{decision_id}", response_model=None)
def get_decision(decision_id: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    d = _own_decision(db, user, decision_id)
    out = _decision_out(db, d)
    db.commit()
    return out


class ApproveIn(BaseModel):
    role: str = Field(default="buyer", pattern=r"^[a-z][a-z_]{1,39}$")


@router.post("/decisions/{decision_id}/approve", response_model=None)
def approve_decision(decision_id: str, body: ApproveIn, user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    d = _own_decision(db, user, decision_id)
    if d.status not in ("pending", records.STALE):
        raise HTTPException(409, "Only a pending or stale decision can be approved.")
    if records.approve(db, d, body.role) is None:
        raise HTTPException(422, "This kind of decision has no tracked inputs to approve.")
    db.flush()
    out = _decision_out(db, d)
    db.commit()
    return out


# ------------------------------------------------------------------ X-06
@router.get("/audit/verify", response_model=None)
def audit_verify(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    return audit_chain.verify_chain(db)
