import os
import tempfile
from collections.abc import Callable, Iterator

import pytest

# Isolated DB, storage and outbox per test session, set before the app modules read settings.
_tmp = tempfile.mkdtemp(prefix="pdesk_test_")
from tests.ops_db_url import database_url_for_process  # noqa: E402  # W9: per-xdist-worker database

os.environ["DATABASE_URL"] = database_url_for_process(_tmp)
os.environ["STORAGE_DIR"] = f"{_tmp}/storage"
os.environ["OUTBOX_DIR"] = f"{_tmp}/outbox"
os.environ["SESSION_SECRET"] = "test-secret"
os.environ["SCHEDULER"] = "off"
os.environ.setdefault("DEMO_TEMPLATE", "off")     # tests patch agents per test; the template copy has its own tests
os.environ["LLM_MODE"] = "off"             # tests never call a real model; LLM paths use recorded fixtures
os.environ["PDESK_ENV_FILE"] = "none"      # W7: a developer's .env never changes test results (app/config.py dotenv_files)
os.environ.setdefault("LOG_LEVEL", "INFO")  # W7: development defaults to DEBUG; keep test logs at the old INFO level
os.environ["ADMIN_URL_TOKEN"] = "test-admin-token-0123456789abcdefghijklmnopqrstu"
os.environ["ADMIN_VIEW_TOKEN"] = "test-view-token-0123456789abcdefghijklmnopqrstuv"
# W1: production requires a password login. The older suites sign in through the dev-only /identify route,
# which exists only while AUTH_REQUIRED=false; tests that cover the real login switch it on with `auth_on`.
os.environ["AUTH_REQUIRED"] = "false"
os.environ["ADMIN_EMAILS"] = "boss@example.com"
os.environ["ADMIN_VIEW_EMAILS"] = "auditor@example.com"
# W8: the per-user ask/upload limits (app.security.limits) would trip on suites that call ask/upload in a tight loop;
# tests/test_security_limits.py switches them back on. The bid-link and login limits stay on everywhere.
os.environ.setdefault("RATE_LIMITS", "off")

TEST_PASSWORD = "correct horse"
# Middle of a fixed 60 s window, so a burst of requests in one test can never straddle a minute boundary.
_PINNED_RATE_CLOCK = 1_800_000_030.0


@pytest.fixture(autouse=True)
def _isolated_rate_limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Rate-limit counters are process-wide: start and end every test with empty counters, and pin the limiter's
    clock so 'N requests then a 429' assertions do not depend on where the wall clock is inside the minute."""
    from app import ratelimit

    monkeypatch.setattr(ratelimit, "_clock", lambda: _PINNED_RATE_CLOCK)
    ratelimit.reset()
    yield
    ratelimit.reset()


def _config_rows() -> dict[str, object] | None:
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.errors import DB_ERRORS
    from app.models import ConfigEntry
    try:
        with sessionmaker(get_engine())() as db:
            return {r.key: r.value for r in db.scalars(select(ConfigEntry))}
    except DB_ERRORS:                                 # tables not created yet
        return None


def _secret_names() -> set[str] | None:
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.errors import DB_ERRORS
    from app.models import SecretRow
    try:
        with sessionmaker(get_engine())() as db:
            return set(db.scalars(select(SecretRow.name)))
    except DB_ERRORS:
        return None


def _drop_new_secrets(before: set[str] | None) -> None:
    """A provider key a test saves in the console would make the AI look available in later tests."""
    now = _secret_names()
    if before is None or now is None or now <= before:
        return
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine
    from app.models import SecretRow
    with sessionmaker(get_engine())() as db:
        for name in now - before:
            db.delete(db.get(SecretRow, name))
        db.commit()


@pytest.fixture(autouse=True)
def _isolated_console_settings() -> Iterator[None]:
    """Console values now beat the environment everywhere (runtime_config.get reads the database even without a
    session), so a setting one test saves must not leak into the next: drop rows a test added and restore changed ones."""
    from app import runtime_config

    from app import secret_store

    before, secrets_before = _config_rows(), _secret_names()
    runtime_config.reset_cache()
    secret_store.forget()
    yield
    _drop_new_secrets(secrets_before)
    secret_store.forget()
    after = _config_rows()
    if before is not None and after is not None and after != before:
        from sqlalchemy.orm import sessionmaker

        from app.db import get_engine
        from app.models import ConfigEntry
        with sessionmaker(get_engine())() as db:
            for key in after:
                if key not in before:
                    db.delete(db.get(ConfigEntry, key))
                elif after[key] != before[key]:
                    db.get(ConfigEntry, key).value = before[key]
            db.commit()
    runtime_config.reset_cache()


@pytest.fixture
def auth_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Switch the real login on for one test (AUTH_REQUIRED=true) and start with clean rate-limit counters."""
    from app import ratelimit
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "auth_required", True)
    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def login() -> Callable[..., object]:
    """Shared login helper: `login(client, email, password=TEST_PASSWORD)` signs the client in via POST /auth/login."""
    def _login(client: object, email: str, password: str = TEST_PASSWORD) -> object:
        r = client.post("/api/v1/auth/login", json={"email": email, "password": password})  # type: ignore[attr-defined]
        assert r.status_code == 200, r.text
        return r
    return _login
