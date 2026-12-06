"""X-04 replay provider: recorded runs replay byte-identically; a changed prompt is a clear ReplayMiss; replay never
calls a provider and needs no key."""
import json

import pytest

from app.config import get_settings
from app.llm import cache, registry, replay, router
from app.llm.router import Usage


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    cache.flush()
    monkeypatch.setenv("LLM_REPLAY_DIR", str(tmp_path / "replays"))
    monkeypatch.setenv("LLM_REPLAY_ID", "unit")
    get_settings.cache_clear()
    yield
    router.set_transport(None)
    cache.flush()
    monkeypatch.undo()
    get_settings.cache_clear()


def _fake(model, messages, response_model, params):
    return response_model(text="Vendor A is recommended on the lowest leveled price."), Usage(120, 30)


FACTS = {"facts": ["Vendor A has the lowest leveled price at INR 4,00,00,000."]}


def _record(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cloud")
    router.set_transport(replay.recording_transport(_fake))
    router.complete("a3.narrative", FACTS)
    router.set_transport(None)


def test_record_then_replay_twice_is_byte_identical(monkeypatch):
    _record(monkeypatch)
    monkeypatch.setenv("LLM_MODE", "replay")
    outs = [json.dumps(router.complete("a3.narrative", FACTS).data.model_dump(), sort_keys=True) for _ in range(2)]
    assert outs[0] == outs[1]
    assert "Vendor A" in outs[0]


def test_replay_needs_no_key_and_no_network(monkeypatch):
    _record(monkeypatch)
    monkeypatch.setenv("LLM_MODE", "replay")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    def boom(*a, **k):
        raise AssertionError("network transport must never be used in replay mode")

    monkeypatch.setattr(router, "_litellm_transport", boom)
    assert router.prompt_available("a3.narrative")
    assert router.complete("a3.narrative", FACTS).data.text


def test_changed_prompt_is_a_clear_replay_miss(monkeypatch):
    _record(monkeypatch)
    monkeypatch.setenv("LLM_MODE", "replay")
    with pytest.raises(replay.ReplayMiss) as e:
        router.complete("a3.narrative", {"facts": ["Vendor A has the lowest leveled price at INR 3,90,00,000."]})
    assert "No recorded response" in str(e.value) and "record it again" in str(e.value)


def test_replay_miss_lets_agents_fall_back_to_rules(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "replay")
    assert router.try_complete("a3.narrative", FACTS) is None          # nothing recorded: rules path, never a call out


def test_live_is_the_cloud_path(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    assert router.mode() == "cloud"


def test_replay_id_cannot_escape_the_folder(monkeypatch):
    with pytest.raises(ValueError):
        replay.replay_dir("../etc")


def test_run_info_counts_calls(monkeypatch):
    assert replay.run_info() == {}
    _record(monkeypatch)
    info = replay.run_info()
    assert info["calls"] == 1 and info["replay_id"] == "unit"


def test_registry_prompt_used():
    assert registry.get("a3.narrative").response_model == "Narrative"
