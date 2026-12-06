"""Helpers behind the admin routes: secret encryption at rest, the config-change impact text, month-to-date LLM cost and user lookup."""
from __future__ import annotations

import base64
import hashlib
import os
from typing import Any

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.api.admin_session import ADMIN_COOKIE as ADMIN_COOKIE
from app.api.admin_session import MAX_FAILS as MAX_FAILS
from app.api.admin_session import NOT_FOUND_HTML as NOT_FOUND_HTML
from app.api.admin_session import PREFIX as PREFIX
from app.api.admin_session import SEC_HEADERS as SEC_HEADERS
from app.api.admin_session import SESSION_H as SESSION_H
from app.api.admin_session import STATE as STATE
from app.api.admin_session import Admin as Admin
from app.api.admin_session import _actor as _actor
from app.api.admin_session import _admin_from_user as _admin_from_user
from app.api.admin_session import _console_page as _console_page
from app.api.admin_session import _log_access as _log_access
from app.api.admin_session import _record_admin_session as _record_admin_session
from app.api.admin_session import _signer as _signer
from app.api.admin_session import _State as _State
from app.api.admin_session import admin as admin
from app.api.admin_session import not_found as not_found
from app.api.admin_session import writer as writer
from app.config import get_settings
from app.models import Item, SecretRow, User


def _llm_cost() -> float:
    try:
        from app.llm.router import month_to_date_cost

        return round(float(month_to_date_cost()), 4)
    except ImportError:  # month_to_date_cost already returns 0.0 when the database is unreadable
        return 0.0


def impact(db: Session, key: str, value: Any) -> str:
    if key.startswith("agents.") and key.endswith(".mode") and value in ("disabled", "paused"):
        code = key.split(".")[1]
        n_items = db.scalar(select(func.count()).select_from(Item))
        dep = {
            "A6": f"{n_items} item(s) lose disruption inputs",
            "A5": "risk falls back to quote-only ranges",
            "A2": "vendors shown as 'not checked'",
            "A3": "bids listed without leveling",
        }.get(code, "its cards are hidden")
        users = db.scalar(select(func.count()).select_from(User))
        return f"Hides {runtime_config.AGENTS[code]} for {users} user(s); {dep}."
    if key in ("ui.palette", "ui.custom_colors", "ui.lock_palette"):
        users = db.scalar(select(func.count()).select_from(User))
        return f"Changes the colours for everyone ({users} user(s)); open pages update within a few seconds."
    return "No other features are affected."


def _fernet() -> Fernet:
    key = os.getenv("TOKEN_ENCRYPTION_KEY") or base64.urlsafe_b64encode(hashlib.sha256(get_settings().session_secret.encode()).digest())
    return Fernet(key)


def read_secret(db: Session, name: str) -> str | None:
    row = db.get(SecretRow, name)
    return _fernet().decrypt(row.ciphertext.encode()).decode() if row else None


def _user(db: Session, uid: str) -> User:
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "User not found.")
    return u


