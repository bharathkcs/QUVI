"""Purchase mailbox over IMAP: the password is checked on connect, stored encrypted (survives a restart), and only mail that
arrives after connecting is read."""
from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents.a1_intake import mail_providers
from app.main import app
from app.models import Integration


@pytest.fixture
def c() -> Any:
    with TestClient(app) as client:
        client.post("/api/v1/identify", json={"name": "Mailbox Tester", "email": "mailbox@example.com"})
        yield client


def _integration(email: str = "mailbox@example.com") -> Integration | None:
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.models import User
    with sessionmaker(get_engine())() as db:
        uid = db.scalar(select(User.id).where(User.email == email))
        return db.scalar(select(Integration).where(Integration.user_id == uid, Integration.provider == "imap"))


def test_connect_stores_the_password_encrypted_and_starts_at_new_mail(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(mail_providers.IMAPProvider, "latest_uid", lambda self: 4211)
    # Act
    r = c.post("/api/v1/integrations/imap", json={"host": "imap.gmail.com", "user": "buyer@example.com", "password": "app-pass-123"})
    # Assert
    assert r.status_code == 200, r.text
    integ = _integration()
    assert integ is not None and integ.cursor == "4211"                       # the existing inbox is skipped
    assert "app-pass-123" not in str(integ.config) and integ.config["password_enc"]
    from app.api.routes_items import imap_password
    assert imap_password(integ.user_id, integ.config) == "app-pass-123"      # readable after a restart
    assert c.get("/api/v1/integrations").json()["imap_account"] == "buyer@example.com"


def test_a_wrong_password_gives_a_clear_message_and_stores_nothing(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Any) -> int:
        raise OSError("LOGIN failed")
    monkeypatch.setattr(mail_providers.IMAPProvider, "latest_uid", refuse)
    before = _integration()
    r = c.post("/api/v1/integrations/imap", json={"host": "imap.gmail.com", "user": "buyer@example.com", "password": "wrong"})
    assert r.status_code == 422 and "app password" in r.json()["detail"]
    after = _integration()
    assert (before.id if before else None) == (after.id if after else None)


def test_reconnecting_replaces_the_old_mailbox(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mail_providers.IMAPProvider, "latest_uid", lambda self: 7)
    for user in ("first@example.com", "second@example.com"):
        assert c.post("/api/v1/integrations/imap", json={"host": "imap.gmail.com", "user": user, "password": "p"}).status_code == 200
    assert c.get("/api/v1/integrations").json()["imap_account"] == "second@example.com"
