"""Restore a backup made by scripts/backup.py (W9).

    python scripts/restore.py backups/pdesk-backup-<stamp>.tar.gz --force

Safety rules:
  * every file's SHA-256 is checked against manifest.json before anything is touched;
  * archive members that would escape the staging folder (absolute paths, "..", links) are refused;
  * an existing database or storage folder is never deleted: SQLite files and the storage folder are moved aside to
    `<name>.pre-restore-<stamp>`; PostgreSQL is first dumped to `pre-restore-<stamp>.dump` next to the archive;
  * without --force nothing is overwritten.
Stop the app (or scale it to zero) before restoring, then run `alembic upgrade head` and start it again.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup  # noqa: E402  (sibling script: dialect helpers, pg tools, checksums)

ASIDE_TAG = ".pre-restore-"


class RestoreError(RuntimeError):
    """The archive is invalid or the restore would overwrite data without --force."""


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = tar.getmembers()
    for m in members:
        path = PurePosixPath(m.name)
        if path.is_absolute() or ".." in path.parts or m.issym() or m.islnk() or not (m.isfile() or m.isdir()):
            raise RestoreError(f"unsafe archive member refused: {m.name!r}")
    return members


def _unpack(archive: Path, stage: Path) -> dict[str, Any]:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(stage, members=_safe_members(tar), filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise RestoreError(f"cannot read archive: {exc}") from exc
    manifest_path = stage / "manifest.json"
    if not manifest_path.is_file():
        raise RestoreError("manifest.json missing: not a QUVI backup")
    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        file = stage / entry["path"]
        if not file.is_file() or backup.sha256_file(file) != entry["sha256"]:
            raise RestoreError(f"checksum mismatch for {entry['path']}: the archive is damaged or was altered")
    return manifest


def _aside(path: Path, stamp: str) -> Path:
    target = path.with_name(f"{path.name}{ASIDE_TAG}{stamp}")
    path.rename(target)
    return target


def _restore_sqlite(stage: Path, url: str, stamp: str) -> None:
    dumps = [p for p in (stage / "database").iterdir() if p.is_file()]
    if len(dumps) != 1:
        raise RestoreError("expected exactly one SQLite file in the archive")
    dest = backup.sqlite_path(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        sidecar = dest.with_name(dest.name + suffix)
        if sidecar.exists():
            _aside(sidecar, stamp)
    shutil.copy2(dumps[0], dest)


def _restore_postgres(stage: Path, url: str, stamp: str, archive: Path) -> None:
    dump = stage / "database" / "pg.dump"
    if not dump.is_file():
        raise RestoreError("pg.dump missing from the archive")
    args, env = backup.pg_connection(url)
    safety = archive.with_name(f"pre-restore-{stamp}.dump")
    subprocess.run([backup.pg_tool("pg_dump"), "--format=custom", "--file", str(safety), *args], env=env, check=True,
                   timeout=backup.PG_TOOL_TIMEOUT_SECONDS)
    subprocess.run([backup.pg_tool("pg_restore"), "--clean", "--if-exists", "--no-owner", "--no-privileges",
                    "--single-transaction", *args, str(dump)], env=env, check=True, timeout=backup.PG_TOOL_TIMEOUT_SECONDS)


def _restore_storage(stage: Path, storage_dir: Path, stamp: str) -> None:
    source = stage / "storage"
    if storage_dir.exists():
        _aside(storage_dir, stamp)
    if source.is_dir():
        shutil.copytree(source, storage_dir)
    else:
        storage_dir.mkdir(parents=True, exist_ok=True)


def _has_data(url: str, storage_dir: Path) -> bool:
    if backup.dialect_of(url) == "postgresql":
        return True                                      # always treat a live server as holding data
    path = backup.sqlite_path(url)
    return path.exists() or (storage_dir.exists() and any(storage_dir.iterdir()))


def restore_backup(archive: Path, database_url: str, storage_dir: Path, *, force: bool) -> dict[str, Any]:
    """Verify, then restore database + storage. Returns the manifest."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    with tempfile.TemporaryDirectory(prefix="pdesk_restore_") as tmp:
        stage = Path(tmp)
        manifest = _unpack(Path(archive), stage)
        if manifest["dialect"] != backup.dialect_of(database_url):
            raise RestoreError(f"archive is {manifest['dialect']} but DATABASE_URL is {backup.dialect_of(database_url)}")
        if _has_data(database_url, storage_dir) and not force:
            raise RestoreError("existing data found: re-run with --force (current data is kept aside, never deleted)")
        if manifest["dialect"] == "sqlite":
            _restore_sqlite(stage, database_url, stamp)
        else:
            _restore_postgres(stage, database_url, stamp, Path(archive))
        _restore_storage(stage, storage_dir, stamp)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--storage-dir", default=os.getenv("STORAGE_DIR", "data/storage"))
    parser.add_argument("--force", action="store_true", help="replace existing data (it is moved/dumped aside first)")
    ns = parser.parse_args(argv)
    if not ns.database_url:
        parser.error("DATABASE_URL is not set (or pass --database-url)")
    try:
        manifest = restore_backup(Path(ns.archive), ns.database_url, Path(ns.storage_dir), force=ns.force)
    except RestoreError as exc:
        sys.stderr.write(f"[restore] refused: {exc}\n")
        return 2
    sys.stdout.write(f"[restore] restored {len(manifest['files'])} files from {manifest['created_at']} "
                     f"(alembic {manifest['alembic_revision']}). Next: alembic upgrade head, then start the app.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
