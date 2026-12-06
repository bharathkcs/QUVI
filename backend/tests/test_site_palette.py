"""Site-wide colour theme: the console sets it once, every visitor gets it through /bootstrap, no code change or deploy."""
import os
import re

import pytest
from fastapi.testclient import TestClient

from app import runtime_config
from app.config import REPO_ROOT
from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]
GOOD = {"action": "#0369a1", "primary": "#db2777", "shell": "#0c4a6e"}


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        c.get(f"/console/{TOKEN}")
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c
        for key in ("ui.palette", "ui.custom_colors", "ui.lock_palette"):     # leave the site on its defaults for other tests
            c.put(f"/api/v1/admin/config/{key}", json={"value": runtime_config.REGISTRY[key].default})


def _site(client: TestClient) -> dict:
    return client.get("/api/v1/bootstrap").json()["runtime_config"]


def test_palette_settings_are_public_with_safe_defaults():
    with TestClient(app) as visitor:
        rc = _site(visitor)
    assert rc["ui.palette"] == "quvi" and rc["ui.lock_palette"] is False
    assert set(rc["ui.custom_colors"]) == {"action", "primary", "shell"}


def test_console_change_reaches_every_visitor_and_is_audited(admin):
    assert admin.put("/api/v1/admin/config/ui.custom_colors", json={"value": GOOD}).status_code == 200
    assert admin.put("/api/v1/admin/config/ui.palette", json={"value": "custom"}).status_code == 200
    assert admin.put("/api/v1/admin/config/ui.lock_palette", json={"value": True}).status_code == 200
    with TestClient(app) as visitor:                                       # signed out, a different browser
        rc = _site(visitor)
    assert rc["ui.palette"] == "custom" and rc["ui.custom_colors"] == GOOD and rc["ui.lock_palette"] is True
    targets = {a["target"] for a in admin.get("/api/v1/admin/audit").json() if a["action"] == "config.set"}
    assert {"ui.palette", "ui.custom_colors", "ui.lock_palette"} <= targets


@pytest.mark.parametrize("value", [
    {"action": "red", "primary": "#db2777", "shell": "#0c4a6e"},                  # not a hex colour
    {"action": "#0369a1;}body{display:none", "primary": "#db2777", "shell": "#0c4a6e"},  # CSS injection attempt
    {"action": "#0369a1", "primary": "#db2777"},                                    # a colour missing
    {**GOOD, "font": "#000000"},                                                    # an unknown part
    ["#0369a1"],                                                                    # not an object
])
def test_custom_colours_must_be_three_hex_values(admin, value):
    r = admin.put("/api/v1/admin/config/ui.custom_colors", json={"value": value})
    assert r.status_code == 422
    assert admin.post("/api/v1/admin/config/ui.custom_colors/preview", json={"value": value}).status_code == 422


def test_unknown_palette_is_refused(admin):
    assert admin.put("/api/v1/admin/config/ui.palette", json={"value": "neon"}).status_code == 422


def test_palette_names_match_the_web_app():
    """The console offers the palettes defined in web/lib/palettes.ts; the server must accept exactly those."""
    src = (REPO_ROOT / "web" / "lib" / "palettes.ts").read_text(encoding="utf-8")
    web = re.findall(r'^\s*\{\s*key:\s*"([a-z]+)",[^\n]*colors:', src, re.M)   # theme rows only, not the colour parts
    assert web and [*web, "custom"] == runtime_config.REGISTRY["ui.palette"].options
