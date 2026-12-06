"""W7: one typed settings object; tests never read a developer's .env; unsafe production config fails fast."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app import config
from app.config import ConfigError, Settings, dotenv_files, startup_problems, validate_startup

STRONG_SECRET = "s" * 48


def _prod(**over: object) -> Settings:
    base: dict[str, object] = {"app_env": "production", "session_secret": STRONG_SECRET, "auth_required": True,
                               "mcp_enabled": False, "cors_origins": "https://desk.example.com", "cookie_secure": "auto",
                               "demo_mode": False, "auth_min_password_length": 10}
    return Settings(**{**base, **over})


# ------------------------------------------------------------------ .env isolation
def test_test_session_does_not_read_a_dotenv_file():
    assert dotenv_files() is None                                   # conftest sets PDESK_ENV_FILE=none


def test_dotenv_choice(monkeypatch, tmp_path):
    monkeypatch.delenv("PDESK_ENV_FILE", raising=False)
    assert dotenv_files() == (".env", str(config.REPO_ROOT / ".env"))
    monkeypatch.setenv("PDESK_ENV_FILE", str(tmp_path / "x.env"))
    assert dotenv_files() == (str(tmp_path / "x.env"),)
    for off in ("none", "off", ""):
        monkeypatch.setenv("PDESK_ENV_FILE", off)
        assert dotenv_files() is None


def test_explicit_dotenv_file_is_read_and_direct_settings_ignore_it(monkeypatch, tmp_path: Path):
    env = tmp_path / "dev.env"
    env.write_text("LLM_MODE=hybrid\nLOG_LEVEL=WARNING\n", encoding="utf-8")
    monkeypatch.delenv("LLM_MODE", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("LLM_MODE=cloud\n", encoding="utf-8")
    assert "llm_mode" not in Settings().model_fields_set          # a bare Settings() reads the process env only
    monkeypatch.setenv("PDESK_ENV_FILE", str(env))
    s = config.load_settings()
    assert s.llm_mode == "hybrid" and s.log_level == "WARNING"
    monkeypatch.setenv("PDESK_ENV_FILE", "none")
    assert "llm_mode" not in config.load_settings().model_fields_set


# ------------------------------------------------------------------ production validation
def test_safe_production_config_has_no_problems():
    assert startup_problems(_prod()) == []
    assert validate_startup(_prod()) == []


@pytest.mark.parametrize(("over", "needle"), [
    ({"session_secret": "change-me-64-random-chars"}, "SESSION_SECRET"),
    ({"session_secret": "short"}, "SESSION_SECRET"),
    ({"auth_required": False, "admin_url_token": "x" * 40}, "AUTH_REQUIRED"),
    ({"cors_origins": "*"}, "CORS_ORIGINS"),
    ({"cors_origins": "https://a.example.com, *"}, "CORS_ORIGINS"),
    ({"cookie_secure": "false"}, "COOKIE_SECURE"),
    ({"db_echo": True}, "DB_ECHO"),
    ({"log_level": "LOUD"}, "LOG_LEVEL"),
    ({"demo_mode": True}, "DEMO_MODE"),
    ({"auth_min_password_length": 4}, "AUTH_MIN_PASSWORD_LENGTH"),
    ({"mcp_auth_token": "short"}, "MCP_AUTH_TOKEN"),
    ({"admin_url_token": "short"}, "ADMIN_URL_TOKEN"),
    ({"app_env": " PROD ", "demo_mode": True}, "DEMO_MODE"),
])
def test_unsafe_production_config_fails_fast_with_a_clear_message(over, needle):
    with pytest.raises(ConfigError, match=needle) as e:
        validate_startup(_prod(**over))
    assert str(e.value).startswith("QUVI cannot start")


def test_development_only_warns(caplog):
    with caplog.at_level(logging.WARNING, logger="config"):
        problems = validate_startup(Settings(app_env="dev", log_level="LOUD"))
    assert any("LOG_LEVEL" in p for p in problems) and "LOG_LEVEL" in caplog.text


# ------------------------------------------------------------------ log level by environment
@pytest.mark.parametrize(("env", "explicit", "level"), [
    ("production", None, "INFO"), ("staging", None, "INFO"), ("dev", None, "DEBUG"), ("test", None, "WARNING"),
    ("production", "warning", "WARNING"), ("dev", "ERROR", "ERROR"),
])
def test_effective_log_level(env, explicit, level, monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    fields: dict[str, object] = {"app_env": env}
    if explicit is not None:
        fields["log_level"] = explicit
    assert Settings(**fields).effective_log_level == level


@pytest.mark.parametrize("env", ["live", "Prd", "prodution"])
def test_unrecognised_app_env_fails_startup(env):
    with pytest.raises(ConfigError, match="APP_ENV"):
        validate_startup(Settings(app_env=env))


# ------------------------------------------------------------------ W9 review: /metrics must not fail open in production
def test_production_requires_metrics_token_when_metrics_enabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    assert any("METRICS_TOKEN" in p for p in startup_problems(_prod()))
    monkeypatch.setenv("METRICS_TOKEN", "short")
    assert any("METRICS_TOKEN" in p for p in startup_problems(_prod()))
    monkeypatch.setenv("METRICS_TOKEN", "m" * 32)
    assert not any("METRICS_TOKEN" in p for p in startup_problems(_prod()))


def test_production_metrics_off_needs_no_token(monkeypatch):
    monkeypatch.delenv("METRICS_ENABLED", raising=False)
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    assert not any("METRICS_TOKEN" in p for p in startup_problems(_prod()))
