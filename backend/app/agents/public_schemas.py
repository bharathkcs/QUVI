"""JSON Schemas for the stateless specialist tools (TRACK03 Step 5): inputs, outputs and the shared types (Document,
Source, Envelope, Vendor, Bid, ScopeLine), so one tool's output can feed the next. Served at GET /api/v1/schemas and
written to docs/schemas/*.json by scripts/write_schemas.py (a test keeps the two equal)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.base import Envelope


class Document(BaseModel):
    """A document passed by value. `url` is fetched only when the server runs with AGENT_URL_FETCH=on."""
    name: str = Field(max_length=200)
    base64: str | None = None
    url: str | None = None


class Source(BaseModel):
    """Where a value was read: document, page, line and the printed text."""
    document: str
    page: int
    line: int
    text: str


class Sourced(BaseModel):
    value: Any = None
    source: Source | None = None


class ScopeLine(BaseModel):
    scope: str
    treatment: Literal["incl", "excl"]
    amount: float | None = None
    source: Source


class Bid(BaseModel):
    """One bid as read by the rules (extract_bid output). A value without a source is null."""
    document: str
    supplier: Sourced
    total: Sourced
    currency: str | None
    currency_assumed: bool
    delivery_weeks: Sourced
    delivery_range: list[int] | None
    delivery_multiple: bool
    validity_days: Sourced
    validity_conflict: bool
    warranty_months: Sourced
    rating: Sourced
    taxes_excluded: Sourced
    scope: list[ScopeLine]
    unreadable_pages: list[int]
    garbled_pages: list[int]


class Vendor(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: str | None = None
    registry_ids: dict[str, str] | None = None


class LevelBidsInput(BaseModel):
    documents: list[Document] = Field(min_length=2, max_length=10)
    spec: Document | None = None
    currency: str = "INR"
    category: str = "switchgear"


class CheckSubmittalInput(BaseModel):
    spec: Document
    datasheet: Document
    category: str = "switchgear"
    item_code: str | None = None


class PredictLeadTimeInput(BaseModel):
    category: str
    rating: str | None = None
    region: str | None = None
    quantity: int = Field(1, ge=1)
    vendor_quote_weeks: float | None = Field(None, gt=0)


class DiscoverVendorsInput(BaseModel):
    category: str = Field(min_length=1, max_length=120)
    rating: str | None = None
    region: str | None = None
    certifications: list[str] | None = None
    count: int = Field(10, ge=1, le=25)


class ExtractBidInput(BaseModel):
    document: Document


def _schema(model: type[BaseModel], mode: Literal["validation", "serialization"] = "validation") -> dict[str, Any]:
    out: dict[str, Any] = model.model_json_schema(mode=mode)
    out["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return out


def all_schemas() -> dict[str, dict[str, Any]]:
    env = _schema(Envelope, "serialization")
    return {
        "Document": _schema(Document), "Source": _schema(Source), "Envelope": env, "Vendor": _schema(Vendor),
        "Bid": _schema(Bid, "serialization"), "ScopeLine": _schema(ScopeLine),
        "level_bids_from_documents.input": _schema(LevelBidsInput), "level_bids_from_documents.output": env,
        "check_submittal_from_documents.input": _schema(CheckSubmittalInput), "check_submittal_from_documents.output": env,
        "predict_lead_time_for.input": _schema(PredictLeadTimeInput), "predict_lead_time_for.output": env,
        "assess_vendor_by_name.input": _schema(Vendor), "assess_vendor_by_name.output": env,
        "extract_bid.input": _schema(ExtractBidInput), "extract_bid.output": _schema(Bid, "serialization"),
        "discover_vendors.input": _schema(DiscoverVendorsInput), "discover_vendors.output": env,
    }
