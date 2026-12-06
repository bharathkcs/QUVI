"""Back up the database and document storage into one verified archive (W9). Restore with scripts/restore.py.

    python scripts/backup.py                         uses DATABASE_URL, STORAGE_DIR, BACKUP_DIR (default ./backups)
    python scripts/backup.py --out /mnt/backups      write elsewhere
    python scripts/backup.py --prune-only            only apply the retention policy

Archive `pdesk-backup-<UTC timestamp>.tar.gz` contains:
    database/<file>.db   SQLite: an online, consistent copy made with the sqlite3 backup API (safe while the app runs)
    database/pg.dump     PostgreSQL: `pg_dump --format=custom` (the password goes through PGPASSWORD, never argv)
    storage/...          every stored document (local storage backend; S3/MinIO buckets use the provider's versioning)
    manifest.json        dialect, Alembic revision, created_at, SHA-256 of every file
Retention: BACKUP_RETENTION_DAYS (default 30) with at least BACKUP_KEEP_MIN (default 7) archives always kept.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

ARCHIVE_PREFIX = "pdesk-backup-"
ARCHIVE_SUFFIX = ".tar.gz"
DEFAULT_RETENTION_DAYS = 30
DEFAULT_KEEP_MIN = 7
SECONDS_PER_DAY = 86400
HASH_CHUNK = 1 << 20
PG_TOOL_TIMEOUT_SECONDS = 3600


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def dialect_of(url: str) -> str:
    if url.startswith("sqlite"):
        return "sqlite"
    if url.startswith("postgresql"):
        return "postgresql"
    raise ValueError(f"unsupported database URL scheme: {url.split(':', 1)[0]}")


def sqlite_path(url: str) -> Path:
    raw = url.split("///", 1)[1] if "///" in url else ""
    if not raw or raw == ":memory:":
        raise ValueError("an in-memory SQLite database cannot be backed up")
    return Path(raw)


def pg_connection(url: str) -> tuple[list[str], dict[str, str]]:
    """libpq arguments and environment for a postgresql[+driver]:// URL (password only in the environment)."""
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    env = {**os.environ}
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    args = ["--host", parts.hostname or "localhost", "--port", str(parts.port or 5432),
            "--username", unquote(parts.username or "postgres"), "--dbname", parts.path.lstrip("/") or "postgres"]
    return args, env


def pg_tool(name: str) -> str:
    """pg_dump / pg_restore from PG_BIN, PATH, or the dev-only embedded server (pgserver)."""
    exe = name + (".exe" if os.name == "nt" else "")
    if os.getenv("PG_BIN"):
        return str(Path(os.environ["PG_BIN"]) / exe)
    found = shutil.which(name)
    if found:
        return found
    try:
        import pgserver
        return str(Path(pgserver.__file__).parent / "pginstall" / "bin" / exe)
    except ImportError as exc:
        raise SystemExit(f"{name} not found: install the PostgreSQL client tools or set PG_BIN") from exc


def _dump_database(url: str, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    if dialect_of(url) == "sqlite":
        src = sqlite_path(url)
        out = dest / src.name
        with closing(sqlite3.connect(src)) as source, closing(sqlite3.connect(out)) as target:
            source.backup(target)
        return out
    out = dest / "pg.dump"
    args, env = pg_connection(url)
    subprocess.run([pg_tool("pg_dump"), "--format=custom", "--no-owner", "--no-privileges", "--file", str(out), *args],
                   env=env, check=True, timeout=PG_TOOL_TIMEOUT_SECONDS)
    return out


def _alembic_revision(url: str) -> str | None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import SQLAlchemyError
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            row = conn.execute(text("SELECT version_num FROM alembic_version")).first()
        return str(row[0]) if row else None
    except SQLAlchemyError as exc:               # unversioned (create_all) databases have no alembic_version table
        sys.stderr.write(f"[backup] alembic revision unknown: {type(exc).__name__}\n")
        return None
    finally:
        engine.dispose()                         # release the file handle (Windows cannot rename an open SQLite file)


def _manifest(stage: Path, url: str) -> dict[str, Any]:
    files = sorted(p for p in stage.rglob("*") if p.is_file())
    return {"format": 1, "created_at": datetime.now(UTC).isoformat(), "dialect": dialect_of(url),
            "alembic_revision": _alembic_revision(url),
            "files": [{"path": p.relative_to(stage).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)} for p in files]}


def create_backup(database_url: str, storage_dir: Path, out_dir: Path) -> Path:
    """Write one archive and return its path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    archive = out_dir / f"{ARCHIVE_PREFIX}{stamp}{ARCHIVE_SUFFIX}"
    with tempfile.TemporaryDirectory(prefix="pdesk_backup_") as tmp:
        stage = Path(tmp)
        _dump_database(database_url, stage / "database")
        if storage_dir.is_dir():
            shutil.copytree(storage_dir, stage / "storage", ignore=shutil.ignore_patterns(".readyz-*"))
        manifest = _manifest(stage, database_url)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        partial = archive.with_suffix(".partial")
        with tarfile.open(partial, "w:gz") as tar:
            for entry in sorted(stage.iterdir()):
                tar.add(entry, arcname=entry.name)
        partial.replace(archive)                 # never leave a half-written archive under the final name
    return archive


def prune_backups(out_dir: Path, keep_days: int, keep_min: int) -> list[Path]:
    """Delete archives older than keep_days, but always keep the newest keep_min. Returns what was removed."""
    archives = sorted((p for p in out_dir.glob(f"{ARCHIVE_PREFIX}*{ARCHIVE_SUFFIX}") if p.is_file()),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    cutoff = time.time() - keep_days * SECONDS_PER_DAY
    doomed = [p for p in archives[keep_min:] if p.stat().st_mtime < cutoff]
    for path in doomed:
        path.unlink()
    return doomed


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "")
    return int(raw) if raw.strip().isdigit() else default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--storage-dir", default=os.getenv("STORAGE_DIR", "data/storage"))
    parser.add_argument("--out", default=os.getenv("BACKUP_DIR", "backups"))
    parser.add_argument("--keep-days", type=int, default=_env_int("BACKUP_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    parser.add_argument("--keep-min", type=int, default=_env_int("BACKUP_KEEP_MIN", DEFAULT_KEEP_MIN))
    parser.add_argument("--prune-only", action="store_true")
    ns = parser.parse_args(argv)
    out = Path(ns.out)
    if not ns.prune_only:
        if not ns.database_url:
            parser.error("DATABASE_URL is not set (or pass --database-url)")
        archive = create_backup(ns.database_url, Path(ns.storage_dir), out)
        sys.stdout.write(f"[backup] wrote {archive} ({archive.stat().st_size} bytes)\n")
    removed = prune_backups(out, ns.keep_days, ns.keep_min) if out.is_dir() else []
    sys.stdout.write(f"[backup] retention: removed {len(removed)} archive(s) older than {ns.keep_days} days\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
