"""frontend/ is retired: the console, vendor portal and EN/HI/TA strings come from the Next.js export (web/)."""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from app.main import WEB_OUT, app

TOKEN = os.environ["ADMIN_URL_TOKEN"]
BUILT = (WEB_OUT / "admin" / "index.html").exists()


def test_old_frontend_folder_is_gone() -> None:
    assert not (REPO_ROOT / "frontend").exists()


@pytest.mark.parametrize("lang", ["en", "hi", "ta"])
def test_i18n_files_have_the_same_keys(lang: str) -> None:
    base = json.loads((REPO_ROOT / "web" / "public" / "i18n" / "en.json").read_text(encoding="utf-8"))
    other = json.loads((REPO_ROOT / "web" / "public" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    assert set(other) == set(base)
    assert "Try the sample project" in other and "Password or PIN" in other


def test_new_login_strings_are_served_translated() -> None:
    with TestClient(app) as c:
        hi = c.get("/api/v1/i18n/hi").json()
    assert hi["Continue"] != "Continue" and hi["Sign out"] != "Sign out"


@pytest.mark.skipif(not BUILT, reason="web/out not built (make web-build)")
def test_console_is_the_next_page_and_admin_path_is_hidden() -> None:
    with TestClient(app) as c:
        page = c.get(f"/console/{TOKEN}")
        assert page.status_code == 200 and "_next/static" in page.text
        assert c.get("/admin/").status_code == 404 and c.get("/admin").status_code == 404
        assert Path(WEB_OUT / "i18n" / "en.json").exists()
