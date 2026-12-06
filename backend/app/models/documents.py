"""Uploaded documents, retrieval chunks, extractions and verified evidence (spec 7.4, X-01)."""
from __future__ import annotations
from typing import Any

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Embedding, new_id, now


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("project_id", "sha256"),)          # de-duplication
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    package_id: Mapped[str | None] = mapped_column(ForeignKey("packages.id"))
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    kind: Mapped[str] = mapped_column(String(20))        # spec | bid | submittal | schedule | procurement_log | other
    filename: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(80))
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300))
    pages: Mapped[int | None] = mapped_column(Integer)
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    suspicious_content: Mapped[list[Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChunkRow(Base):
    __tablename__ = "chunks"
    __table_args__ = (Index("ix_chunks_doc_page", "document_id", "page"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))   # null for decision-record chunks
    run_id: Mapped[str | None] = mapped_column(String(32))                       # record chunks: the agent run
    kind: Mapped[str] = mapped_column(String(10), default="document")            # document | record
    page: Mapped[int | None] = mapped_column(Integer)
    line_start: Mapped[int | None] = mapped_column(Integer)
    line_end: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list[Any] | None] = mapped_column(JSON)
    section_path: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))                           # embedding cache key
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON)                              # package/item/vendor/kind/agent filters
    embedding: Mapped[list[Any] | None] = mapped_column(Embedding)
    embedding_model: Mapped[str | None] = mapped_column(String(80))


class Extraction(Base):
    __tablename__ = "extractions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    agent: Mapped[str] = mapped_column(String(10))
    schema_name: Mapped[str] = mapped_column(String(60))
    schema_version: Mapped[str] = mapped_column(String(10), default="1.0")
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)
    model: Mapped[str | None] = mapped_column(String(120))                       # "rules" when no LLM was used
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvidenceRow(Base):
    """X-01: a stored, verified citation (doc, page, quote, printed value, resolved value)."""
    __tablename__ = "evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    doc_id: Mapped[str | None] = mapped_column(String(64))
    page: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text)
    value_text: Mapped[str | None] = mapped_column(String(120))
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(30))
    bbox_json: Mapped[list[Any] | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20), default="text")              # text|ocr|table|xlsx|email_body
    ocr_conf: Mapped[float | None] = mapped_column(Float)
    verify_status: Mapped[str] = mapped_column(String(30))
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
