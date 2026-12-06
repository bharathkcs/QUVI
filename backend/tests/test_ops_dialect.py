"""W9 dialect fixes found by running the whole suite on PostgreSQL (scripts/pg_test.py)."""
from __future__ import annotations

from datetime import date

from sqlalchemy import BigInteger, inspect, text
from sqlalchemy.orm import sessionmaker

from app.db import get_engine, init_db
from app.models import Item, Package, Project, RiskRun, User

A7_MAX_SEED = 2**32 - 1          # A7 derives its Monte Carlo seed from a 32-bit hash: values reach 4.29e9 > int4 max


def test_risk_run_seed_is_64_bit_in_the_model():
    assert isinstance(RiskRun.__table__.c.seed.type, BigInteger)


def test_risk_run_accepts_an_unsigned_32_bit_seed():
    init_db()
    factory = sessionmaker(get_engine(), expire_on_commit=False)
    with factory() as db:
        user = User(name="Seed Tester", email="seed-tester@example.com")
        db.add(user)
        db.flush()
        proj = Project(name="seed _SYNTHETIC", created_by=user.id)
        db.add(proj)
        db.flush()
        pkg = Package(project_id=proj.id, code="SEED-01", rfq_ref="RFQ-SEED-01", title="seed")
        db.add(pkg)
        db.flush()
        item = Item(project_id=proj.id, package_id=pkg.id, code="SEED-01", name="seed")
        db.add(item)
        db.flush()
        db.add(RiskRun(item_id=item.id, seed=A7_MAX_SEED, n_sims=10, arrival_p50=date(2027, 1, 1)))
        db.commit()
        assert db.scalar(text("select max(seed) from risk_runs")) >= A7_MAX_SEED


def test_postgres_init_db_creates_the_sql_only_search_objects():
    engine = get_engine()
    init_db()
    if engine.dialect.name != "postgresql":
        return
    cols = {c["name"] for c in inspect(engine).get_columns("chunks")}
    idx = {i["name"] for i in inspect(engine).get_indexes("chunks")}
    assert "tsv" in cols
    assert {"ix_chunks_tsv", "ix_chunks_embedding_hnsw"} <= idx
