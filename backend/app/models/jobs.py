"""Background jobs (TRACK03 gap plan, Step 1): long work (open bids, compare, parse uploads) runs outside the request."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_id, now


class Job(Base):
    """One unit of long work. `idempotency_key` is unique, so a double-click or a retried request finds the same row."""
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_project_id", "project_id"), Index("ix_jobs_status", "status"))
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(40))                 # open_early | leveling_run | bid_upload | project_files
    target: Mapped[str] = mapped_column(String(160))               # what it works on, e.g. "package:<id>"
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    step: Mapped[str | None] = mapped_column(String(120))          # plain words for the UI: "Comparing bids"
    params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    result_ref: Mapped[str | None] = mapped_column(String(160))   # e.g. "agent_run:<id>" or "bid:<id>"
    error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), unique=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
