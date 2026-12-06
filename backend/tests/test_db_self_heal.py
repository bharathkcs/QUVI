"""An older dev database (built before a column existed) is upgraded in place instead of failing with 'no column named X'."""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.db import add_missing_columns
from app.models import Base


def test_missing_nullable_column_is_added_and_data_kept(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE items DROP COLUMN install_days"))
    assert "install_days" not in {c["name"] for c in inspect(engine).get_columns("items")}

    added = add_missing_columns(engine)

    assert "items.install_days" in added
    assert "install_days" in {c["name"] for c in inspect(engine).get_columns("items")}


def test_up_to_date_database_is_left_alone(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    Base.metadata.create_all(engine)

    assert add_missing_columns(engine) == []


def test_missing_index_is_created_and_second_run_is_a_noop(tmp_path) -> None:
    from app.db import add_missing_indexes

    engine = create_engine(f"sqlite:///{tmp_path / 'idx.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP INDEX ix_items_package_id"))

    assert add_missing_indexes(engine) == ["ix_items_package_id"]
    assert add_missing_indexes(engine) == []
