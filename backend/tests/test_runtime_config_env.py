"""Env-backed runtime settings honour values that come only from the .env file (local, non-Docker runs),
and a console value always wins over the environment (no redeploy needed)."""
import pytest

from app import config, runtime_config
from app.config import Settings


@pytest.fixture
def dotenv_only(monkeypatch):
    """LLM_MODE absent from os.environ, present in Settings as if read from .env."""
    monkeypatch.delenv("LLM_MODE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def apply(**fields):
        settings = Settings(**fields)
        monkeypatch.setattr(config, "get_settings", lambda: settings)
        return settings
    return apply


@pytest.fixture(autouse=True)
def _fresh_cache():
    runtime_config.reset_cache()
    yield
    runtime_config.reset_cache()


def test_llm_mode_from_dotenv_is_the_default(dotenv_only, monkeypatch):
    dotenv_only(llm_mode="cloud")
    monkeypatch.setattr(runtime_config, "_stored", lambda db, key: runtime_config._MISSING)
    assert runtime_config.env_value("LLM_MODE") == "cloud"
    assert not runtime_config.is_locked("ai.mode")
    assert runtime_config.get(None, "ai.mode") == "cloud"


def test_code_default_does_not_lock(dotenv_only):
    dotenv_only()                                   # llm_mode only has its code default
    assert runtime_config.env_value("LLM_MODE") is None
    assert runtime_config._fallback(runtime_config.REGISTRY["ai.mode"], "ai.mode") == "none"


def test_process_env_wins_over_dotenv(dotenv_only, monkeypatch):
    dotenv_only(llm_mode="cloud")
    monkeypatch.setenv("LLM_MODE", "off")
    monkeypatch.setattr(runtime_config, "_stored", lambda db, key: runtime_config._MISSING)
    assert runtime_config.get(None, "ai.mode") == "off"


def test_console_value_wins_over_environment(dotenv_only, monkeypatch):
    dotenv_only(llm_mode="cloud")
    assert runtime_config.validate("ai.mode", "off") == "off"
    monkeypatch.setattr(runtime_config, "_stored", lambda db, key: "off" if key == "ai.mode" else runtime_config._MISSING)
    assert runtime_config.get(None, "ai.mode") == "off"


def test_unreadable_database_falls_back_to_environment(dotenv_only, monkeypatch):
    dotenv_only(llm_mode="cloud")
    monkeypatch.setattr(runtime_config, "_stored", lambda db, key: runtime_config._UNREADABLE)
    assert runtime_config.get(None, "ai.mode") == "cloud"


def test_provider_key_from_dotenv_is_reported(dotenv_only):
    dotenv_only(openai_api_key="sk-test-not-real")
    assert runtime_config.env_value("OPENAI_API_KEY") == "sk-test-not-real"


def test_litellm_does_not_reload_dotenv():
    import os
    assert os.environ.get("LITELLM_MODE") == "PRODUCTION"


def test_provider_key_passed_explicitly_from_settings(monkeypatch):
    from app.llm import router
    settings = Settings(openai_api_key="sk-test-not-real", azure_openai_api_key="az-test", azure_openai_endpoint="https://x.test",
                        azure_openai_api_version="2025-01-01")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    assert router._provider_credentials("openai/gpt-4.1") == {"api_key": "sk-test-not-real"}
    assert router._provider_credentials("azure/dep") == {"api_key": "az-test", "api_base": "https://x.test",
                                                         "api_version": "2025-01-01"}
    assert router._provider_credentials("ollama/qwen") == {}
