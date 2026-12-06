"""W9: scripts/smoke_deploy.py passes against the app in-process (the same script runs against the container)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "smoke_deploy.py"


def _load():
    spec = importlib.util.spec_from_file_location("ops_smoke_deploy", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                     # dataclasses look the module up while the class is built
    spec.loader.exec_module(mod)
    return mod


smoke = _load()


@pytest.fixture()
def client(auth_on):
    with TestClient(app) as c:
        yield c


def test_smoke_passes_end_to_end(client):
    result = smoke.run_smoke(client)
    failed = [s for s in result.steps if not s.ok and s.name != "web UI served at /"]
    assert not failed, failed
    names = {s.name for s in result.steps}
    assert {"answer hero", "proof page data", "load demo (recorded run)", "login (new email creates the account)"} <= names
    assert len([s for s in result.steps if s.name not in ("liveness /healthz", "readiness /readyz")]) >= 12


def test_smoke_reports_failures_instead_of_raising(client, monkeypatch):
    s = smoke.Smoke(client)
    s.run("wrong expectation", "GET", "/healthz", expect=418)
    assert not s.passed
    assert "expected HTTP 418" in s.steps[0].detail
    md = smoke.report_markdown(s, "http://x")
    assert "FAIL" in md and "| wrong expectation |" in md
