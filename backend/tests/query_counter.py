"""W13 test helper: count the SQL statements a block of code sends to the database.

    with count_queries() as q:
        client.get("/api/v1/projects/<id>/items")
    assert q.count <= 12, q.report()

Listens on the shared engine (app.db.get_engine) with SQLAlchemy's `before_cursor_execute` event, so it sees every
statement the request path runs (ORM and Core alike), including the session's own lookups. SQLite connection pragmas
and transaction control (BEGIN/COMMIT/ROLLBACK/SAVEPOINT) are not counted: they are not queries an N+1 would multiply.
Reads of `config_entries` are ignored by default: app.runtime_config caches them for 5 s, so whether a request re-reads
them depends on the wall clock, not on the code under test (pass `ignore_tables=()` to count them too).
"""
from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import event

from app.db import get_engine

_NOT_A_QUERY = re.compile(r"^\s*(PRAGMA|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b", re.IGNORECASE)


@dataclass
class QueryLog:
    statements: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def count(self) -> int:
        return len(self.statements)

    def add(self, sql: str) -> None:
        with self._lock:
            self.statements.append(sql)

    def report(self, limit: int = 40) -> str:
        """The statements, numbered and shortened, for an assertion message."""
        lines = [f"{self.count} statements:"]
        lines += [f"{i + 1:3d}. {' '.join(s.split())[:160]}" for i, s in enumerate(self.statements[:limit])]
        if self.count > limit:
            lines.append(f"... and {self.count - limit} more")
        return "\n".join(lines)


@contextmanager
def count_queries(ignore_tables: tuple[str, ...] = ("config_entries",)) -> Iterator[QueryLog]:
    """Record every SQL statement executed on the app engine inside the block (see the module docstring)."""
    log = QueryLog()
    engine = get_engine()
    ignored = re.compile(r"\b(?:" + "|".join(map(re.escape, ignore_tables)) + r")\b") if ignore_tables else None

    def _before(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if _NOT_A_QUERY.match(statement) or (ignored is not None and ignored.search(statement)):
            return
        log.add(statement)

    event.listen(engine, "before_cursor_execute", _before)
    try:
        yield log
    finally:
        event.remove(engine, "before_cursor_execute", _before)
