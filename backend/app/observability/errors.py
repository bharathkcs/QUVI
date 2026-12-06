"""Optional error tracking (W9). Off by default; no runtime dependency.

Set SENTRY_DSN (any Sentry-compatible endpoint, e.g. Sentry, GlitchTip) and install `sentry-sdk` in the image to turn it on.
Personal data is never sent (send_default_pii=False) and performance tracing stays off unless SENTRY_TRACES_SAMPLE_RATE is set."""
from __future__ import annotations

import importlib
import logging
import os

from app.observability import settings

log = logging.getLogger("pdesk.observability")
DEFAULT_TRACES_SAMPLE_RATE = 0.0


def _traces_rate() -> float:
    try:
        return float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", str(DEFAULT_TRACES_SAMPLE_RATE)))
    except ValueError:
        log.warning("SENTRY_TRACES_SAMPLE_RATE is not a number; using %s", DEFAULT_TRACES_SAMPLE_RATE)
        return DEFAULT_TRACES_SAMPLE_RATE


def init_error_tracking() -> bool:
    """Initialise the SDK when a DSN is configured. Returns True when error tracking is active."""
    dsn = settings.sentry_dsn()
    if not dsn:
        return False
    try:
        sdk = importlib.import_module("sentry_sdk")
    except ImportError:
        log.warning("SENTRY_DSN is set but sentry_sdk is not installed; error tracking stays off")
        return False
    sdk.init(dsn=dsn, environment=settings.app_env(), send_default_pii=False, traces_sample_rate=_traces_rate(),
             release=os.getenv("APP_VERSION") or None)
    log.info("error tracking on")
    return True
