"""Operational switches read from the environment on every call (so tests and operators can flip them without a restart
of the settings cache). All are off or safe by default."""
from __future__ import annotations

import os

_TRUE = {"1", "true", "yes", "on"}
PRODUCTION_ENVS = {"prod", "production", "staging"}


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    return default if raw is None or raw == "" else raw.strip().lower() in _TRUE


def app_env() -> str:
    return os.getenv("APP_ENV", "dev").strip().lower()


def metrics_enabled() -> bool:
    """METRICS_ENABLED: expose GET /metrics (internal; keep it off the public internet or set METRICS_TOKEN)."""
    return _flag("METRICS_ENABLED", False)


def metrics_token() -> str:
    """METRICS_TOKEN: when set, /metrics needs `Authorization: Bearer <token>`."""
    return os.getenv("METRICS_TOKEN", "").strip()


def require_migrations() -> bool:
    """READY_REQUIRE_MIGRATIONS: /readyz fails unless alembic_version is at head. Default on in production."""
    return _flag("READY_REQUIRE_MIGRATIONS", app_env() in PRODUCTION_ENVS)


def sentry_dsn() -> str:
    """SENTRY_DSN: Sentry-compatible DSN; empty (default) disables error tracking."""
    return os.getenv("SENTRY_DSN", "").strip()
