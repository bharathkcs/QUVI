"""Build a clean zip of QUVI to send to judges:   python scripts/package_for_judges.py [output.zip]

Leaves out everything that is local to this machine or rebuilt on install: the .env file (it can hold a real AI key),
the local database and uploaded files, installed packages (backend/.venv, web/node_modules), build output, caches,
logs and git history. The judge's `python run.py` recreates all of it."""
from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "node_modules", ".next", "out", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
             "test-results", "playwright-report", ".claude"}
SKIP_PATHS = {"data/storage", "data/outbox"}
SKIP_SUFFIXES = (".log", ".tmp", ".db", ".sqlite", ".db-shm", ".db-wal", ".sqlite-shm", ".sqlite-wal", ".pyc")


def wanted(rel: Path) -> bool:
    if any(part in SKIP_DIRS for part in rel.parts[:-1]):
        return False
    posix = rel.as_posix()
    if any(posix == p or posix.startswith(p + "/") for p in SKIP_PATHS):
        return False
    name = rel.name
    if name.startswith(".env") and name != ".env.example":
        return False
    return not name.endswith(SKIP_SUFFIXES)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "QUVI-for-judges.zip"
    files: list[Path] = []
    for here, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]   # never walk into node_modules, .venv, .git ...
        files += [Path(here, n) for n in names if wanted(Path(here, n).relative_to(ROOT))]
    files.sort()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, Path("QUVI") / p.relative_to(ROOT))
    print(f"Wrote {out} ({len(files)} files, {out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
