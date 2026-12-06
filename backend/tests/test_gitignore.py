"""W7: the repository ignores caches, local databases, build output, secrets and pickles."""
from __future__ import annotations

from app.config import REPO_ROOT

REQUIRED = (".mypy_cache/", ".pytest_cache/", "__pycache__/", "*.db", "data/*.db", "web/out/", ".next/", "**/node_modules/",
            ".env", "*.pkl", "*.pickle", "*.joblib", ".ruff_cache/", ".coverage", "htmlcov/", "*.log")


def test_gitignore_covers_caches_databases_build_output_and_pickles():
    lines = {ln.strip() for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
    assert [p for p in REQUIRED if p not in lines] == []


def test_example_env_is_not_ignored():
    lines = {ln.strip() for ln in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
    assert "!.env.example" in lines
