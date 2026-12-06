from alembic import context
from sqlalchemy import create_engine

from app.config import get_settings
from app.db import migration_lock
from app.models import Base

url = get_settings().database_url
SQL_ONLY = {"tsv", "ix_chunks_tsv", "ix_chunks_embedding_hnsw"}   # created with raw SQL on PostgreSQL (generated column, HNSW, GIN)


def include_object(obj, name, type_, reflected, compare_to):
    return not (reflected and compare_to is None and name in SQL_ONLY)


def run():
    engine = create_engine(url)
    with engine.connect() as conn:
        # W9: replicas that start together run `alembic upgrade head` one at a time (PostgreSQL advisory lock); the second
        # runner waits, then finds the schema already at head and does nothing.
        with migration_lock(conn):
            conn.commit()                       # the lock is session-level; end the implicit transaction it opened
            context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True, include_object=include_object,
                              render_as_batch=url.startswith("sqlite"))
            with context.begin_transaction():
                context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    run()
