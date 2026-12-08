"""Projects, packages, items and the physical supply network (spec 7.1, 7.2)."""
from __future__ import annotations
from typing import Any

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, new_id, now


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    site_city: Mapped[str | None] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ProjectMember(Base):
    __tablename__ = "project_members"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="owner")               # owner only in the first release


class Package(Base):
    __tablename__ = "packages"
    __table_args__ = (UniqueConstraint("project_id", "code"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    code: Mapped[str] = mapped_column(String(40))
    rfq_ref: Mapped[str] = mapped_column(String(60))                      # BR-02: RFQ-<CODE>
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(60), default="switchgear")
    status: Mapped[str] = mapped_column(String(20), default="draft")   # draft|open|closed|awaiting_award|awarded
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grace_hours: Mapped[int] = mapped_column(Integer, default=0)
    unsealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_early_by: Mapped[str | None] = mapped_column(String(120))
    awarded_vendor: Mapped[str | None] = mapped_column(String(200))
    award_reason: Mapped[str | None] = mapped_column(Text)
    awarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("project_id", "code"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    package_id: Mapped[str | None] = mapped_column(ForeignKey("packages.id"))
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    required_on_site: Mapped[date | None] = mapped_column(Date)           # None => "date needed" (BR-51)
    total_float_days: Mapped[int | None] = mapped_column(Integer)
    origin_country: Mapped[str | None] = mapped_column(String(80))
    origin_city: Mapped[str | None] = mapped_column(String(80))
    ship_mode: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="open")
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(80))           # lead-time category, e.g. "MV switchgear"
    rating_class: Mapped[str | None] = mapped_column(String(40))
    manufacturer_region: Mapped[str | None] = mapped_column(String(40))
    quoted_lead_time_weeks: Mapped[float | None] = mapped_column(Float)
    po_date: Mapped[date | None] = mapped_column(Date)
    submittal_state: Mapped[str] = mapped_column(String(20), default="not_submitted")
    release_date: Mapped[date | None] = mapped_column(Date)
    route: Mapped[list[Any] | None] = mapped_column(JSON)
    lane_code: Mapped[str | None] = mapped_column(String(40))
    is_import: Mapped[bool] = mapped_column(Boolean, default=False)
    install_days: Mapped[float | None] = mapped_column(Float)          # W5: site installation duration; None => config default
    shipped_eta: Mapped[date | None] = mapped_column(Date)             # TRACK03 Step 10: carrier / supplier ETA once shipped
    eta_source: Mapped[str | None] = mapped_column(String(300))        # who said so: "email from ...", "set by ..."
    tracking: Mapped[dict[str, Any] | None] = mapped_column(JSON)      # {carrier, number, ship_date, po_refs}


class ItemAlias(Base):
    __tablename__ = "item_aliases"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    alias: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(20))                              # spec | bid | po | schedule
    source_ref: Mapped[str | None] = mapped_column(String(200))
    match_confidence: Mapped[float | None] = mapped_column(Float)
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, default=False)


class RouteRow(Base):
    __tablename__ = "routes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), unique=True)
    legs: Mapped[list[Any]] = mapped_column(JSON)                  # [{from, to, mode, points: [geo_point_codes]}]


class GeoPoint(Base):
    __tablename__ = "geo_points"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))                                # port | chokepoint | city | plant
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    aliases: Mapped[list[Any] | None] = mapped_column(JSON)


class ScheduleLink(Base):
    """A7-03: package dependency graph edge."""
    __tablename__ = "schedule_links"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), index=True)
    pred: Mapped[str] = mapped_column(String(60))
    succ: Mapped[str] = mapped_column(String(60))
    lag_days: Mapped[float] = mapped_column(Float, default=0.0)
