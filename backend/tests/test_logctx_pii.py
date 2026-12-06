"""W7: logs are PII-safe (emails masked; passwords, PINs, tokens and keys never written) and levelled by environment."""
from __future__ import annotations

import json
import logging
import sys

import pytest

from app.config import Settings
from app.logctx import APP_LOGGERS, JsonFormatter, configure_app_loggers, mask_email, scrub


def _record(msg: str, *args: object, exc: bool = False) -> logging.LogRecord:
    exc_info = None
    if exc:
        try:
            raise ValueError("login failed for jane.doe@example.com with password=hunter2")
        except ValueError:
            exc_info = sys.exc_info()
    return logging.LogRecord("app.auth", logging.ERROR, __file__, 1, msg, args or None, exc_info)


def test_mask_email_keeps_first_letter_and_domain():
    assert mask_email("jane.doe@example.com") == "j***@example.com"
    assert mask_email("x@a.io") == "x***@a.io"


@pytest.mark.parametrize(("raw", "leaked"), [
    ("user jane.doe@example.com signed in", "jane.doe@example.com"),
    ("password=hunter2 rejected", "hunter2"),
    ('{"password": "hunter2"}', "hunter2"),
    ("pin: 4821", "4821"),
    ("Authorization: Bearer abc.def.ghi-123", "abc.def.ghi-123"),
    ("api_key=sk-live-0123456789", "sk-live-0123456789"),
    ("session=Zx9_secretcookie", "Zx9_secretcookie"),
    ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl seen", "eyJhbGciOiJIUzI1NiJ9"),
])
def test_scrub_removes_secrets_and_emails(raw, leaked):
    out = scrub(raw)
    assert leaked not in out and "***" in out


def test_scrub_leaves_ordinary_text_alone():
    text = "A3 ranked 3 bids for package RFQ-ABC-01 in 42 ms"
    assert scrub(text) == text


def test_json_formatter_scrubs_message_args_and_traceback():
    line = json.loads(JsonFormatter().format(_record("reset sent to %s (token=%s)", "a.b@corp.example", "t0k3n-xyz", exc=True)))
    blob = json.dumps(line)
    assert "a.b@corp.example" not in blob and "t0k3n-xyz" not in blob and "hunter2" not in blob
    assert "jane.doe@example.com" not in blob and "a***@corp.example" in line["msg"]
    assert line["level"] == "ERROR" and line["logger"] == "app.auth" and "ValueError" in line["exc"]


def test_json_formatter_applies_extra_redactors():
    fmt = JsonFormatter(redactors=(lambda s: s.replace("/console/abc", "/console/***"),))
    assert json.loads(fmt.format(_record("GET /console/abc")))["msg"] == "GET /console/***"


@pytest.mark.parametrize(("env", "level"), [("production", logging.INFO), ("dev", logging.DEBUG), ("test", logging.WARNING)])
def test_app_loggers_follow_the_environment(env, level, monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    before = {n: logging.getLogger(n).level for n in APP_LOGGERS}
    configure_app_loggers(Settings(app_env=env))
    try:
        assert all(logging.getLogger(n).level == level for n in APP_LOGGERS)
    finally:
        for n, lvl in before.items():
            logging.getLogger(n).setLevel(lvl)


@pytest.mark.parametrize("key", ["csrf_token", "client_secret", "x_api_key", "smtp_password", "imap_password", "s3_secret_key", "db_password"])
def test_compound_secret_keys_are_masked(key):
    from app.logctx import scrub
    assert "hunter2xyz" not in scrub(f"{key}=hunter2xyz")
    assert "hunter2xyz" not in scrub(f'{{"{key}": "hunter2xyz"}}')


def test_benign_keys_survive():
    from app.logctx import scrub
    assert scrub("mapping=abc") == "mapping=abc"
