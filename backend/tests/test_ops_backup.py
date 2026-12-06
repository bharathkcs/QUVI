"""W9: backup and restore of database + storage, checksum verification, retention of old backups."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import tarfile
import time
from contextlib import closing
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"ops_{name}", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


backup = _load("backup")
restore = _load("restore")


def _make_site(root: Path) -> tuple[str, Path]:
    root.mkdir(parents=True)
    db = root / "app.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("create table t (id integer primary key, v text)")
        conn.executemany("insert into t (v) values (?)", [("a",), ("b",)])
    storage = root / "storage"
    (storage / "ab").mkdir(parents=True)
    (storage / "ab" / "doc.pdf").write_bytes(b"%PDF-1.4 synthetic")
    return f"sqlite:///{db.as_posix()}", storage


def test_sqlite_backup_then_restore_round_trip(tmp_path):
    # Arrange
    url, storage = _make_site(tmp_path / "site")
    out = tmp_path / "backups"
    # Act
    archive = backup.create_backup(url, storage, out)
    with closing(sqlite3.connect(tmp_path / "site" / "app.db")) as conn, conn:
        conn.execute("insert into t (v) values ('after-backup')")
    (storage / "ab" / "doc.pdf").write_bytes(b"changed")
    restore.restore_backup(archive, url, storage, force=True)
    # Assert
    with closing(sqlite3.connect(tmp_path / "site" / "app.db")) as conn:
        assert [r[0] for r in conn.execute("select v from t order by id")] == ["a", "b"]
    assert (storage / "ab" / "doc.pdf").read_bytes() == b"%PDF-1.4 synthetic"
    aside = [p.name for p in (tmp_path / "site").iterdir() if ".pre-restore-" in p.name]
    assert len(aside) == 2, "the replaced database and storage are kept aside, never deleted"


def test_manifest_has_checksums_and_restore_rejects_tampering(tmp_path):
    url, storage = _make_site(tmp_path / "site")
    archive = backup.create_backup(url, storage, tmp_path / "b")
    with tarfile.open(archive) as tar:
        manifest = json.load(tar.extractfile("manifest.json"))  # type: ignore[arg-type]
    assert manifest["dialect"] == "sqlite"
    assert {f["path"] for f in manifest["files"]} >= {"database/app.db", "storage/ab/doc.pdf"}
    assert all(len(f["sha256"]) == 64 for f in manifest["files"])
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(archive) as src, tarfile.open(tampered, "w:gz") as dst:
        for member in src.getmembers():
            data = src.extractfile(member)
            if member.name == "storage/ab/doc.pdf":
                import io
                payload = b"evil"
                member.size = len(payload)
                dst.addfile(member, io.BytesIO(payload))
            else:
                dst.addfile(member, data)
    with pytest.raises(restore.RestoreError, match="checksum"):
        restore.restore_backup(tampered, url, storage, force=True)


def test_restore_refuses_to_overwrite_without_force(tmp_path):
    url, storage = _make_site(tmp_path / "site")
    archive = backup.create_backup(url, storage, tmp_path / "b")
    with pytest.raises(restore.RestoreError, match="--force"):
        restore.restore_backup(archive, url, storage, force=False)


def test_restore_rejects_path_traversal(tmp_path):
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        import io
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(restore.RestoreError):
        restore.restore_backup(evil, f"sqlite:///{(tmp_path / 'x.db').as_posix()}", tmp_path / "s", force=True)
    assert not (tmp_path / "escape.txt").exists()


def test_retention_prunes_old_backups_but_keeps_a_minimum(tmp_path):
    for i in range(5):
        p = tmp_path / f"pdesk-backup-2026010{i}T000000Z.tar.gz"
        p.write_bytes(b"x")
        old = time.time() - (40 - i) * 86400
        os.utime(p, (old, old))
    fresh = tmp_path / "pdesk-backup-20261205T000000Z.tar.gz"
    fresh.write_bytes(b"x")
    removed = backup.prune_backups(tmp_path, keep_days=30, keep_min=3)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert len(left) == 3 and fresh.name in left
    assert len(removed) == 3


@pytest.mark.skipif(not os.getenv("TEST_PG_ADMIN_URL"), reason="needs PostgreSQL (scripts/pg_test.py sets TEST_PG_ADMIN_URL)")
def test_postgres_backup_restore_round_trip(tmp_path):
    import psycopg
    admin = os.environ["TEST_PG_ADMIN_URL"].replace("postgresql+psycopg://", "postgresql://")
    name = f"pdesk_bk_{os.getpid()}"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}"')
        c.execute(f'CREATE DATABASE "{name}"')
    plain = admin.rsplit("/", 1)[0] + f"/{name}"
    try:
        with psycopg.connect(plain, autocommit=True) as c:
            c.execute("create table t (id serial primary key, v text)")
            c.execute("insert into t (v) values ('a'), ('b')")
        storage = tmp_path / "storage"
        storage.mkdir()
        (storage / "f.txt").write_text("x")
        url = plain.replace("postgresql://", "postgresql+psycopg://")
        archive = backup.create_backup(url, storage, tmp_path / "b")
        with psycopg.connect(plain, autocommit=True) as c:
            c.execute("insert into t (v) values ('after')")
        restore.restore_backup(archive, url, storage, force=True)
        with psycopg.connect(plain) as c:
            assert [r[0] for r in c.execute("select v from t order by id")] == ["a", "b"]
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
