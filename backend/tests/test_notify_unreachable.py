"""A mail server or SMS gateway that cannot be reached (some hosts block outbound SMTP) must not crash the caller:
the message is written to the outbox instead. Live failure: loading the sample project raised an alert e-mail, the SMTP
connect failed with "Network is unreachable", and the whole load returned 500."""
import json
import smtplib

import httpx
import pytest

from app.notify import service


@pytest.fixture
def outbox(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "OUTBOX", tmp_path)
    return tmp_path


def test_email_falls_back_to_outbox_when_smtp_is_unreachable(outbox, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.invalid")

    def unreachable(*_a, **_k):
        raise OSError(101, "Network is unreachable")
    monkeypatch.setattr(smtplib, "SMTP", unreachable)

    rec = service.send_email("buyer@example.com", "Route alert", "Hormuz closed")

    assert rec["delivery"] == "outbox" and rec["error"] == "OSError"
    saved = [json.loads(p.read_text()) for p in outbox.glob("*_email_*.json")]
    assert saved and saved[0]["subject"] == "Route alert"


def test_sms_and_call_fall_back_to_outbox_when_twilio_fails(outbox, monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_test")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+10000000000")

    def down(*_a, **_k):
        raise httpx.ConnectError("unreachable")
    monkeypatch.setattr(service, "_twilio", down)

    assert service.send_sms("+910000000000", "alert")["delivery"] == "outbox"
    assert service.place_call("+910000000000", "alert")["delivery"] == "outbox"
    assert len(list(outbox.glob("*.json"))) == 2
