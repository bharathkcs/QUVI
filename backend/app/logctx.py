"""Request id carried through every log line of a request (IMPROVEMENT_PLAN R-06).

The HTTP middleware sets the id; `RequestIdFilter` copies it onto each log record so the JSON formatter can
write it. A caller-supplied `X-Request-ID` is accepted only if it is short and made of safe characters (no log
injection); otherwise a fresh id is generated.

W7: `JsonFormatter` scrubs every line (`scrub`: e-mails masked, passwords/PINs/tokens/keys removed, tracebacks
included and scrubbed too) and `configure_app_loggers` sets the level by environment."""
from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.config import Settings

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_SAFE_ID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def accept_request_id(header_value: str | None) -> str:
    """The id to use for this request: the caller's if it is safe, else a new random one."""
    if header_value and _SAFE_ID.match(header_value):
        return header_value
    return uuid.uuid4().hex[:16]


def set_request_id(rid: str | None) -> Token[str | None]:
    return _request_id.set(rid)


def reset_request_id(token: Token[str | None]) -> None:
    _request_id.reset(token)


def current_request_id() -> str | None:
    return _request_id.get()


# Who the current request acts for (user id, project id), so an AI call made while serving it can be attributed in the
# admin console's AI call log. Set by the HTTP middleware; None in background work.
_request_actor: ContextVar[tuple[str | None, str | None]] = ContextVar("request_actor", default=(None, None))


def set_request_actor(user_id: str | None, project_id: str | None) -> Token[tuple[str | None, str | None]]:
    return _request_actor.set((user_id, project_id))


def reset_request_actor(token: Token[tuple[str | None, str | None]]) -> None:
    _request_actor.reset(token)


def current_request_actor() -> tuple[str | None, str | None]:
    return _request_actor.get()


class RequestIdFilter(logging.Filter):
    """Adds `request_id` to records that do not already carry one."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            rid = _request_id.get()
            if rid is not None:
                record.request_id = rid
        return True


# ------------------------------------------------------------------------------------------- W7: PII-safe logs
APP_LOGGERS = ("pdesk", "app", "llm", "outbox")
_MASK = "***"
_EMAIL = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+\-]*@([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})\b")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)?")
_AUTH_HEADER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/\-]{6,}=*")
_SECRET_KV = re.compile(
    r"""(?ix)(?<![A-Za-z0-9])((?:[A-Za-z0-9_\-]*(?:password|passwd|pwd|secret|token|api[_-]?key|authorization|session|cookie)[A-Za-z0-9_\-]*)|pin)
        (["']?\s*[:=]\s*["']?)([^\s"',;&}]+)""")


def mask_email(email: str) -> str:
    """jane.doe@example.com -> j***@example.com (enough to tell users apart in a log, not to identify them)."""
    m = _EMAIL.fullmatch(email.strip())
    return f"{m.group(1)}{_MASK}@{m.group(2)}" if m else _MASK


def scrub(text: str) -> str:
    """Mask e-mail addresses and remove passwords, PINs, tokens, keys and session values from free text."""
    text = _JWT.sub(_MASK, text)
    text = _AUTH_HEADER.sub(lambda m: f"{m.group(1)} {_MASK}", text)
    text = _SECRET_KV.sub(lambda m: f"{m.group(1)}{m.group(2)}{_MASK}", text)
    return _EMAIL.sub(lambda m: f"{m.group(1)}{_MASK}@{m.group(2)}", text)


_EXTRA_FIELDS = ("request_id", "run_id", "method", "path", "status", "ms", "user_id")


class JsonFormatter(logging.Formatter):
    """NFR-09 / W7: one JSON object per line; message, path and traceback scrubbed of PII and secrets."""

    def __init__(self, redactors: tuple[Callable[[str], str], ...] = ()) -> None:
        super().__init__()
        self.redactors = redactors

    def clean(self, text: str) -> str:
        for redact in self.redactors:
            text = redact(text)
        return scrub(text)

    def format(self, record: logging.LogRecord) -> str:
        d: dict[str, object] = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                                "logger": record.name, "msg": self.clean(record.getMessage())}
        for k in _EXTRA_FIELDS:
            if hasattr(record, k):
                v = getattr(record, k)
                d[k] = self.clean(v) if isinstance(v, str) else v
        if record.exc_info:
            d["exc"] = self.clean(self.formatException(record.exc_info))
        return json.dumps(d, default=str)


def configure_app_loggers(settings: Settings) -> str:
    """Set the application loggers to the level for this environment (Settings.effective_log_level); returns it."""
    level = settings.effective_log_level
    for name in APP_LOGGERS:
        logging.getLogger(name).setLevel(level)
    return level
