"""Owner 2026-12-08 cost controls: Global Watch runs once a day for at most about a minute and never calls the AI;
supplier-check emails use the ready-made templates unless the AI drafts are switched on. No real provider is called."""
from __future__ import annotations

from typing import Any

import pytest

from app import runtime_config
from app.agents.a6_global_watch.agent import llm_classify
from app.main import run_watch_once
from tests.test_llm_agents import Fake, _a2, _draft, _ident, cloud


def test_global_watch_defaults_are_once_a_day_one_minute_no_ai() -> None:
    assert runtime_config.get(None, "agents.A6.poll_minutes") == 1440
    assert runtime_config.get(None, "agents.A6.max_run_seconds") == 60
    assert runtime_config.get(None, "agents.A6.use_ai") is False


def test_global_watch_never_asks_the_ai_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr("app.llm.router.prompt_available", lambda name: asked.append(name) or True)
    assert llm_classify("Port of Chennai closed after cyclone warning", {"code": "INMAA"}) is None
    assert asked == []


class _Query:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def filter(self, *_: Any) -> "_Query":
        return self

    def all(self) -> list[Any]:
        return self.rows


class _Db:
    def __init__(self, n: int) -> None:
        self.rows, self.commits = [object() for _ in range(n)], 0

    def query(self, _: Any) -> _Query:
        return _Query(self.rows)

    def commit(self) -> None:
        self.commits += 1

    def get(self, *_: Any) -> None:                        # runtime_config looks up stored overrides: none here
        return None


def test_a_watch_run_stops_when_its_minute_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter([0, 0, 30, 61, 61, 61])                    # start, project 1, project 2, then over the 60 s budget
    polled: list[Any] = []
    monkeypatch.setattr("app.conductor.workflow.on_watch_poll", lambda db, p: polled.append(p))
    db = _Db(5)
    assert run_watch_once(db, clock=lambda: next(ticks)) == 2
    assert len(polled) == 2 and db.commits == 1


def test_supplier_emails_use_templates_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Fake(VendorIdentity=_ident(), EmailDraft=_draft("Dear Vendor B, please share your GST registration certificate."))
    cloud(monkeypatch, fake)
    e = _a2()
    assert e.result["next_steps"] and all(s["email_draft"]["body"].startswith("Dear ") for s in e.result["next_steps"])
    assert not any(kind == "EmailDraft" for kind, _ in fake.calls)


def test_ai_drafts_when_switched_on_are_written_once_per_supplier(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Fake(VendorIdentity=_ident(), EmailDraft=_draft("Dear Vendor B, please share your GST registration certificate."))
    cloud(monkeypatch, fake)
    monkeypatch.setattr("app.agents.a2_vendor_trust.agent._ai_drafts_on", lambda: True)
    monkeypatch.setattr("app.agents.a2_vendor_trust.agent._DRAFT_CACHE", {})
    _a2()
    first = sum(1 for kind, _ in fake.calls if kind == "EmailDraft")
    _a2()
    assert first == 5 and sum(1 for kind, _ in fake.calls if kind == "EmailDraft") == first
