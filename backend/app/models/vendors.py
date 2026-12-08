"""Vendors, trust checks, certificates and the bid/RFQ lifecycle (spec 7.3, A1, A2)."""
from __future__ import annotations
from typing import Any

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_id, now


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))
    gstin: Mapped[str | None] = mapped_column(String(20))
    label: Mapped[str | None] = mapped_column(String(20))
    ml_risk_score: Mapped[float | None] = mapped_column(Float)
    assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_id: Mapped[str | None] = mapped_column(String(32))


class VendorCheck(Base):
    __tablename__ = "vendor_checks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"))
    check_type: Mapped[str] = mapped_column(String(40))
    result: Mapped[str] = mapped_column(String(20))
    value: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(500))
    checked_at: Mapped[str | None] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(10), default="mock")


class VendorContact(Base):
    __tablename__ = "vendor_contacts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"))
    name: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(30))


class VendorAssessment(Base):
    __tablename__ = "vendor_assessments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"))
    package_id: Mapped[str | None] = mapped_column(ForeignKey("packages.id"))
    label: Mapped[str] = mapped_column(String(20))                               # VERIFIED | HIGH_RISK | UNVERIFIED
    rule_reasons: Mapped[list[Any] | None] = mapped_column(JSON)
    ml_score: Mapped[float | None] = mapped_column(Float)
    checks_completed_pct: Mapped[float | None] = mapped_column(Float)
    next_steps: Mapped[list[Any] | None] = mapped_column(JSON)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Certificate(Base):
    """A2-01: vendor certificates with validity dates."""
    __tablename__ = "certificates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    vendor_id: Mapped[str | None] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(30))                                 # iso|bis|type_test|other
    number: Mapped[str | None] = mapped_column(String(80))
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    document_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_id: Mapped[str] = mapped_column(ForeignKey("packages.id"))
    vendor_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)      # AC-03.1: only the hash is stored
    status: Mapped[str] = mapped_column(String(20), default="created")     # created|invited|opened|submitted|updated|declined
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Bid(Base):
    __tablename__ = "bids"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_id: Mapped[str] = mapped_column(ForeignKey("packages.id"))
    invite_id: Mapped[str | None] = mapped_column(ForeignKey("invites.id"))
    vendor_name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(10))                        # portal|email|upload
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(10), default="sealed")      # sealed|open
    receipt_no: Mapped[str] = mapped_column(String(60))
    form: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    document_ids: Mapped[list[Any] | None] = mapped_column(JSON)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    content_hash: Mapped[str | None] = mapped_column(String(64))                  # A1-02 sha256 of normalised bytes
    resent_at: Mapped[list[Any] | None] = mapped_column(JSON)                          # A1-02 re-sent dates


class Clarification(Base):
    __tablename__ = "clarifications"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_id: Mapped[str] = mapped_column(ForeignKey("packages.id"))
    invite_id: Mapped[str | None] = mapped_column(ForeignKey("invites.id"))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    shared_with_all: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("provider", "provider_message_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    provider: Mapped[str] = mapped_column(String(20))
    provider_message_id: Mapped[str] = mapped_column(String(200))
    sender: Mapped[str] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20))                        # matched|needs_user|correspondence
    package_code: Mapped[str | None] = mapped_column(String(40))
    match_method: Mapped[str | None] = mapped_column(String(30))
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # TRACK03 Step 2 (additive): what the Intake inbox shows and needs to file a bid later by hand
    attachments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)   # [{name, kind, size, sha256, key, read}]
    body_excerpt: Mapped[str | None] = mapped_column(Text)
    bid_id: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)


class VendorDeliveryHistory(Base):
    """One delivered order of a vendor: quoted vs actual lead time (W5). Filled when a PO is marked delivered and by the
    CSV import (`source`), so real history can replace the synthetic dataset. `vendor_key` is the lower-cased,
    whitespace-collapsed name (the same vendor typed two ways is one vendor)."""
    __tablename__ = "vendor_delivery_history"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    vendor_key: Mapped[str] = mapped_column(String(200), index=True)
    vendor_name: Mapped[str] = mapped_column(String(200))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"))
    item_code: Mapped[str | None] = mapped_column(String(40))
    category: Mapped[str | None] = mapped_column(String(80))
    quoted_weeks: Mapped[float] = mapped_column(Float)
    actual_weeks: Mapped[float] = mapped_column(Float)
    order_date: Mapped[date | None] = mapped_column(Date)
    delivered_on: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), default="delivered_po")      # delivered_po | csv_import | synthetic
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
