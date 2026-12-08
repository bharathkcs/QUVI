"""Step 12 (TRACK03 gap plan): go-live hardening that lives in the repo. Every variable the TRACK03 work reads is in
.env.example and the runbook (with its safe default), uploads are rate limited (bulk supplier-name suggestions too),
and the stateless agent calls have their own limit."""
from __future__ import annotations

import re

import pytest

from app.config import REPO_ROOT
from app.security import limits

TRACK03_VARS = ["JOBS_RUNNER", "JOBS_POOL_SIZE", "AGENT_URL_FETCH", "RATE_LIMIT_AGENTS_PER_MIN", "VENDOR_DISCOVERY",
                "OPENCORPORATES_API_TOKEN", "OPENCORPORATES_JURISDICTION", "ALTERNATIVES_WEB_SEARCH", "CATALOGUE_URLS",
                "BRAVE_SEARCH_API_KEY", "CARRIER_TRACKING", "REAL_PUBLIC_DIR", "ADMIN_SELF_CLAIM", "GEOIP_AUTO_UPDATE"]
OFF_BY_DEFAULT = ["AGENT_URL_FETCH", "VENDOR_DISCOVERY", "ALTERNATIVES_WEB_SEARCH", "CARRIER_TRACKING"]


def _example() -> dict[str, str]:
    out = {}
    for line in (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9_]+)=([^#\s]*)", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


@pytest.mark.parametrize("name", TRACK03_VARS)
def test_every_new_variable_is_documented(name: str) -> None:
    assert name in _example(), f"{name} missing from .env.example"
    assert name in (REPO_ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8"), f"{name} missing from docs/RUNBOOK.md"


@pytest.mark.parametrize("name", OFF_BY_DEFAULT)
def test_outbound_switches_ship_off(name: str) -> None:
    assert _example()[name] == "off"


@pytest.mark.parametrize("path", ["/api/v1/packages/abc/bids/upload", "/api/v1/packages/abc/bids/suggest-name",
                                  "/api/v1/projects/abc/files"])
def test_upload_paths_are_rate_limited(path: str) -> None:
    up = next(r for r in limits.API_RULES if r.name == "upload")
    assert up.matches("POST", path)


def test_agent_calls_have_their_own_limit() -> None:
    rule = next(r for r in limits.API_RULES if r.name == "agents")
    assert rule.matches("POST", "/api/v1/agents/level-bids") and rule.per_min() == 20
