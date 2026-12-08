"""REST twins of the stateless specialist tools (TRACK03 Step 5): /api/v1/agents/*. Signed-in users only; no project is
needed and nothing is stored. Bodies follow docs/schemas/*.input.json; a bad document is a 400 with the reason. The
handlers are plain `def`, so FastAPI runs the parsing and agents in its thread pool, never on the event loop."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.agents import stateless
from app.agents.public_schemas import (CheckSubmittalInput, DiscoverVendorsInput, ExtractBidInput, LevelBidsInput,
                                       PredictLeadTimeInput, Vendor, all_schemas)
from app.deps import current_user
from app.models import User

router = APIRouter(prefix="/api/v1")


def _call(fn: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except ValueError as e:                     # bad input: the message says which document and why
        raise HTTPException(400, str(e)[:400]) from e


def _doc(d: Any) -> dict[str, Any] | None:
    return d.model_dump() if d is not None else None


@router.get("/schemas")
def schemas(user: User = Depends(current_user)) -> dict[str, Any]:
    return all_schemas()


@router.post("/agents/level-bids")
def level_bids(body: LevelBidsInput, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.level_bids_from_documents, [d.model_dump() for d in body.documents], _doc(body.spec),
                 body.currency, body.category)


@router.post("/agents/check-submittal")
def check_submittal(body: CheckSubmittalInput, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.check_submittal_from_documents, body.spec.model_dump(), body.datasheet.model_dump(),
                 body.category, body.item_code)


@router.post("/agents/predict-lead-time")
def predict_lead_time(body: PredictLeadTimeInput, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.predict_lead_time_for, body.category, body.rating, body.region, body.quantity,
                 body.vendor_quote_weeks)


@router.post("/agents/assess-vendor")
def assess_vendor(body: Vendor, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.assess_vendor_by_name, body.name, body.country, body.registry_ids)


@router.post("/agents/extract-bid")
def extract_bid(body: ExtractBidInput, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.extract_bid, body.document.model_dump())


@router.post("/agents/discover-vendors")
def discover_vendors(body: DiscoverVendorsInput, user: User = Depends(current_user)) -> dict[str, Any]:
    return _call(stateless.discover_vendors, body.category, body.rating, body.region, body.certifications, body.count)
