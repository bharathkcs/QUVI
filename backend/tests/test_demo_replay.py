"""X-04 acceptance: the recorded demo run (data/replays/demo, _SYNTHETIC) replays with no key and no network, and two
replays give the same results. Any attempt to reach a real provider fails the test."""
import json

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm import replay
from app.main import app

VOLATILE = ("id", "run_id", "created_at", "updated_at", "checked_at", "generated_at", "project_id", "decision_id",
            "document_id", "source_id", "source_ids", "sources", "evidence_id", "replay_id", "world_version")


def _stable(x):
    if isinstance(x, dict):
        return {k: _stable(v) for k, v in sorted(x.items()) if k not in VOLATILE and not k.endswith("_id") and not k.endswith("_at")}
    if isinstance(x, list):
        return [_stable(v) for v in x]
    return x


@pytest.fixture()
def recorded(monkeypatch):
    get_settings.cache_clear()
    if not replay.run_info().get("calls"):
        pytest.skip("no recorded demo run in data/replays/demo (run scripts/record_demo_replay.py)")
    try:
        import litellm

        def _no_network(*a, **k):
            raise AssertionError("replay mode reached litellm")
        monkeypatch.setattr(litellm, "completion", _no_network)
    except ImportError:
        pass
    yield
    get_settings.cache_clear()


def _results(c, pid):
    out = {}
    for pkg in c.get(f"/api/v1/projects/{pid}/packages").json():
        r = c.get(f"/api/v1/packages/{pkg['id']}/answer")
        out[pkg["code"]] = _stable(r.json()) if r.status_code == 200 else r.status_code
    return out


def test_recorded_demo_replays_identically_without_network(recorded):
    with TestClient(app) as c:
        c.post("/api/v1/identify", json={"name": "Replay Tester", "email": "replay@example.com"})
        first = c.post("/api/v1/demo/load?mode=recorded").json()
        second = c.post("/api/v1/demo/load?mode=recorded").json()
        assert first["replay"]["available"] and first["llm_mode"] == "replay" and second["llm_mode"] == "replay"
        a, b = _results(c, first["project_id"]), _results(c, second["project_id"])
    assert a and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
