"""Admin console changes reach the AI at once (no .env edit, no redeploy): per-activity switch and model, and a
provider key saved as a console secret. No provider is called: a fake transport records the model chosen."""
import os

import pytest
from fastapi.testclient import TestClient

from app.llm import activities, router
from app.main import app

TOKEN = os.environ["ADMIN_URL_TOKEN"]


class Fake:
    def __init__(self):
        self.models = []

    def __call__(self, model, messages, response_model, params):
        self.models.append(model)
        return {"text": "ok"}, router.Usage()


@pytest.fixture()
def admin():
    with TestClient(app) as c:
        assert c.get(f"/console/{TOKEN}").status_code == 200
        c.post("/api/v1/admin/session/name", json={"name": "Asha"})
        yield c


def _prompt_of(activity: str) -> str:
    from app.llm import registry
    return next(n for n in sorted(registry._all()) if n.startswith(activity + "."))


def test_switching_an_activity_off_falls_back_to_rules(admin, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cloud")
    router.set_transport(Fake())
    try:
        name = _prompt_of("a7")
        assert activities.is_on(name)
        assert admin.put("/api/v1/admin/config/ai.use.a7", json={"value": False}).status_code == 200
        assert not activities.is_on(name)
        with pytest.raises(router.LLMUnavailable, match="switched off"):
            router.complete(name, {})
    finally:
        router.set_transport(None)


def test_activity_model_goes_first(admin, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cloud")
    router.set_transport(Fake())
    try:
        admin.put("/api/v1/admin/config/ai.activity_model.a3", json={"value": "openai/gpt-4.1-mini"})
        assert activities.model_for("a3.anything") == "openai/gpt-4.1-mini"
        assert router.candidates("EXTRACTION", "openai/gpt-4.1-mini")[0] == "openai/gpt-4.1-mini"
        assert activities.model_for("a4.anything") == ""
    finally:
        router.set_transport(None)


def test_console_ai_mode_beats_environment(admin, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cloud")
    assert router.mode() == "cloud"
    admin.put("/api/v1/admin/config/ai.mode", json={"value": "off"})
    assert router.mode() == "off"


def test_provider_key_saved_in_console_is_used(admin, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    assert router.provider_key("openai_api_key") == ""
    admin.put("/api/v1/admin/secrets/OPENAI_API_KEY", json={"value": "sk-synthetic-console-0000"})
    assert router.provider_key("openai_api_key") == "sk-synthetic-console-0000"
    assert router._provider_credentials("openai/gpt-4.1-mini") == {"api_key": "sk-synthetic-console-0000"}


def test_supplier_search_switch_lives_in_the_console(admin, monkeypatch):
    from app.agents.a9_vendor_discovery.providers import discovery_on
    monkeypatch.delenv("VENDOR_DISCOVERY", raising=False)
    assert discovery_on() is False
    monkeypatch.setenv("VENDOR_DISCOVERY", "on")
    assert discovery_on() is True
    admin.put("/api/v1/admin/config/features.supplier_search", json={"value": False})
    assert discovery_on() is False
