"""Decision records: who decided, on which facts (IMPROVEMENT_PLAN X-03).

Each recommendation and approval writes a `decision_inputs` row: `decided_by` (rules | model | human:<role>),
`inputs_hash` (sha256 of the canonical JSON of every input fact), `rules_version` and `model_version`; the
decision row carries the latest hash. When the facts change (a new or corrected bid version, a new document),
the recomputed hash differs, the decision becomes `STALE` and the award is blocked until someone re-approves.

Award recommendations created anywhere (the conductor) are stamped by a `before_flush` hook, so no caller
has to remember to do it.
"""
from __future__ import annotations
from typing import Any

import hashlib
import json
import logging

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentRun, Bid, Decision, DecisionInput, Document, Package, new_id

log = logging.getLogger("trust.decisions")
RULES_VERSION = "rules-2026.12"
STALE = "STALE"
STALE_REASON = "inputs_changed"


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def inputs_hash(facts: Any) -> str:
    return hashlib.sha256(canonical_json(facts).encode("utf-8")).hexdigest()


def _award_facts(db: Session, d: Decision) -> dict[str, Any] | None:
    code = (d.subject or {}).get("package_code")
    pkg = db.scalar(select(Package).where(Package.project_id == d.project_id, Package.code == code)) if code else None
    if pkg is None:
        return None
    bids = []
    for b in db.scalars(select(Bid).where(Bid.package_id == pkg.id)):
        shas = sorted(x for x in db.scalars(select(Document.sha256).where(Document.id.in_(b.document_ids or []))))
        bids.append({"vendor": b.vendor_name, "version": b.version, "documents": shas, "form": b.form})
    bids.sort(key=lambda x: (x["vendor"], x["version"]))
    return {"package": code, "recommended": (d.subject or {}).get("recommended"), "bids": bids}


def facts_for(db: Session, d: Decision) -> dict[str, Any] | None:
    """The input facts a decision depends on (None = this decision type is not tracked)."""
    if d.decision_type == "award":
        return _award_facts(db, d)
    return None


def _model_version(db: Session, d: Decision) -> str:
    run_id = (d.subject or {}).get("run_id")
    run = db.get(AgentRun, run_id) if run_id else None
    return ",".join(run.models or []) if run and run.models else "rules"


def record(db: Session, d: Decision, decided_by: str, facts: dict[str, Any] | None = None) -> DecisionInput | None:
    facts = facts if facts is not None else facts_for(db, d)
    if facts is None:
        return None
    h = inputs_hash(facts)
    row = DecisionInput(id=new_id(), decision_id=d.id, inputs_hash=h, facts_json=facts, decided_by=decided_by,
                        rules_version=RULES_VERSION, model_version=_model_version(db, d))
    db.add(row)
    d.inputs_hash, d.rules_version, d.model_version = h, row.rules_version, row.model_version
    return row


def current_hash(db: Session, d: Decision) -> str | None:
    facts = facts_for(db, d)
    return inputs_hash(facts) if facts is not None else None


def check_stale(db: Session, d: Decision) -> bool:
    """True (and status STALE) when the facts changed since the last record. Done decisions are history."""
    if d.status == STALE:
        return True
    if d.status != "pending" or not d.inputs_hash:
        return False
    now_hash = current_hash(db, d)
    if now_hash is not None and now_hash != d.inputs_hash:
        d.status = STALE
        db.flush()
        log.info("decision %s is STALE: inputs changed", d.id)
        return True
    return False


def approve(db: Session, d: Decision, role: str) -> DecisionInput | None:
    """A human approval on the current facts; a STALE decision becomes pending again."""
    row = record(db, d, f"human:{role}")
    if d.status == STALE:
        d.status = "pending"
    return row


def records_of(db: Session, decision_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(DecisionInput).where(DecisionInput.decision_id == decision_id).order_by(DecisionInput.created_at))
    return [{"decided_by": r.decided_by, "inputs_hash": r.inputs_hash, "rules_version": r.rules_version,
             "model_version": r.model_version, "created_at": r.created_at, "facts": r.facts_json} for r in rows]


@sa_event.listens_for(Session, "before_flush")
def _stamp_recommendations(session: Session, flush_context: Any, instances: Any) -> None:
    new = [o for o in session.new if isinstance(o, Decision) and o.decision_type == "award" and not o.inputs_hash]
    if not new:
        return
    with session.no_autoflush:
        for d in new:
            if d.id is None:
                d.id = new_id()
            try:
                record(session, d, "rules")
            except Exception:                                   # a missing record must never block the recommendation
                log.exception("could not stamp decision record for %s", d.id)
