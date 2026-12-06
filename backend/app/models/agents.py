"""Agent runs, the item passport, decisions and the structured agent outputs (spec 7.2, 7.5, 8.1)."""
from __future__ import annotations
from typing import Any

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_id, now


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(String(32))
    subject_key: Mapped[str | None] = mapped_column(String(200))       # package:SWG-01 | item:SWG-01 | vendor:<name> | watch
    agent: Mapped[str] = mapped_column(String(40))
    trigger: Mapped[str] = mapped_column(String(10), default="user")
    trigger_ref: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20))
    input_hash: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    envelope: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    models: Mapped[list[Any] | None] = mapped_column(JSON)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    steps: Mapped[list[Any] | None] = mapped_column(JSON)                    # node step log (spec 8.3)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    world_version: Mapped[str | None] = mapped_column(String(64))                 # A6-07 event-set hash
    llm_mode: Mapped[str | None] = mapped_column(String(10))                      # X-04 off | replay | live
    replay_id: Mapped[str | None] = mapped_column(String(80))


class PassportEvent(Base):
    __tablename__ = "passport_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    package_id: Mapped[str | None] = mapped_column(ForeignKey("packages.id"))
    agent: Mapped[str] = mapped_column(String(10))
    event_type: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    prev_hash: Mapped[str | None] = mapped_column(String(64))                     # X-06 hash chain (additive)
    hash: Mapped[str | None] = mapped_column(String(64))


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    decision_type: Mapped[str] = mapped_column(String(30))                 # award|email_match|open_early|deviation
    subject: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")     # pending|done
    chosen: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inputs_hash: Mapped[str | None] = mapped_column(String(64))                   # X-03; status may become STALE
    rules_version: Mapped[str | None] = mapped_column(String(40))
    model_version: Mapped[str | None] = mapped_column(String(80))


class DecisionInput(Base):
    """X-03: the facts a decision/approval was made on; a changed hash makes the approval STALE."""
    __tablename__ = "decision_inputs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    decision_id: Mapped[str] = mapped_column(String(32), index=True)
    inputs_hash: Mapped[str] = mapped_column(String(64))
    facts_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    decided_by: Mapped[str] = mapped_column(String(120))                          # rules | model | human:<role>
    rules_version: Mapped[str | None] = mapped_column(String(40))
    model_version: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LevelingRun(Base):
    __tablename__ = "leveling_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_id: Mapped[str] = mapped_column(ForeignKey("packages.id"))
    status: Mapped[str] = mapped_column(String(20))
    recommended_vendor: Mapped[str | None] = mapped_column(String(200))
    recommendation: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LevelingLine(Base):
    __tablename__ = "leveling_lines"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    leveling_run_id: Mapped[str] = mapped_column(ForeignKey("leveling_runs.id"))
    vendor: Mapped[str] = mapped_column(String(200))
    scope_item: Mapped[str] = mapped_column(String(200))
    treatment: Mapped[str] = mapped_column(String(20))      # included|excluded|priced_separately|not_mentioned|condition
    quoted_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    adder_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    adder_basis: Mapped[str | None] = mapped_column(String(20))                  # vendor_stated | peer_median | unpriced
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    anomaly_flag: Mapped[str | None] = mapped_column(String(40))
    sources: Mapped[list[Any] | None] = mapped_column(JSON)
    gap_source: Mapped[str | None] = mapped_column(String(30))                    # A3 ladder: vendor|peer_median|allowance|unpriced
    alternate: Mapped[bool | None] = mapped_column(Boolean)
    tax_basis: Mapped[str | None] = mapped_column(String(20))                     # incl_gst | excl_gst | unknown
    qty_rfq: Mapped[float | None] = mapped_column(Float)


class SubmittalReview(Base):
    __tablename__ = "submittal_reviews"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    spec_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    overall: Mapped[str] = mapped_column(String(30))
    counts: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    est_resubmittal_days: Mapped[int | None] = mapped_column(Integer)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RequirementCheck(Base):
    __tablename__ = "requirement_checks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(ForeignKey("submittal_reviews.id"))
    req_code: Mapped[str] = mapped_column(String(20))
    parameter: Mapped[str] = mapped_column(String(200))
    operator: Mapped[str | None] = mapped_column(String(30))
    spec_value: Mapped[str | None] = mapped_column(String(200))
    spec_unit: Mapped[str | None] = mapped_column(String(30))
    submittal_value: Mapped[str | None] = mapped_column(String(200))
    submittal_unit: Mapped[str | None] = mapped_column(String(30))
    verdict: Mapped[str] = mapped_column(String(20))                             # COMPLIES|DEVIATES|MISSING|NEEDS_REVIEW
    rule_applied: Mapped[str | None] = mapped_column(Text)
    spec_source: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    submittal_source: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class ClauseResult(Base):
    """A4: one row per spec clause with its status (every clause accounted for)."""
    __tablename__ = "clause_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    review_id: Mapped[str | None] = mapped_column(String(32), index=True)
    clause_id: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))                               # COMPLIES|DEVIATES|MISSING|NOT_ASSESSED|NEEDS_REVIEW
    basis: Mapped[str | None] = mapped_column(String(60))
    evidence_id: Mapped[str | None] = mapped_column(String(32))


class LeadTimePrediction(Base):
    __tablename__ = "lead_time_predictions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    p10_weeks: Mapped[float | None] = mapped_column(Float)
    p50_weeks: Mapped[float | None] = mapped_column(Float)
    p90_weeks: Mapped[float | None] = mapped_column(Float)
    p10_date: Mapped[date | None] = mapped_column(Date)
    p50_date: Mapped[date | None] = mapped_column(Date)
    p90_date: Mapped[date | None] = mapped_column(Date)
    method: Mapped[str | None] = mapped_column(String(20))                       # ml | benchmark_prior | quote_only
    quote_basis: Mapped[str | None] = mapped_column(String(30))                  # A5-03
    parsed_from: Mapped[str | None] = mapped_column(String(200))
    ambiguous: Mapped[bool | None] = mapped_column(Boolean)
    model_version: Mapped[str | None] = mapped_column(String(40))
    drivers: Mapped[list[Any] | None] = mapped_column(JSON)
    n_comparables: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RiskRun(Base):
    __tablename__ = "risk_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    p_late: Mapped[float | None] = mapped_column(Float)
    expected_delay_days: Mapped[float | None] = mapped_column(Float)
    arrival_p10: Mapped[date | None] = mapped_column(Date)
    arrival_p50: Mapped[date | None] = mapped_column(Date)
    arrival_p90: Mapped[date | None] = mapped_column(Date)
    n_sims: Mapped[int | None] = mapped_column(Integer)
    seed: Mapped[int | None] = mapped_column(BigInteger)                 # W9: A7 seeds are unsigned 32-bit (> int4 max on PostgreSQL)
    inputs: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    drivers: Mapped[list[Any] | None] = mapped_column(JSON)
    actions: Mapped[list[Any] | None] = mapped_column(JSON)
    rank: Mapped[float | None] = mapped_column(Float)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AlternativeRow(Base):
    __tablename__ = "alternatives"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    product_name: Mapped[str] = mapped_column(String(200))
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    datasheet_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    requirements_met: Mapped[int] = mapped_column(Integer)
    requirements_total: Mapped[int] = mapped_column(Integer)
    gaps: Mapped[list[Any] | None] = mapped_column(JSON)
    sources: Mapped[list[Any] | None] = mapped_column(JSON)
    run_id: Mapped[str | None] = mapped_column(String(32))


class WatchEventRow(Base):
    __tablename__ = "watch_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(String(120), unique=True)
    location: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    severity_final: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    group_id: Mapped[str] = mapped_column(String(120))
    severity: Mapped[int] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text)
    channels: Mapped[list[Any]] = mapped_column(JSON)
    affected_items: Mapped[list[Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="open")        # open|handled|snoozed|resolved
    snooze_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
