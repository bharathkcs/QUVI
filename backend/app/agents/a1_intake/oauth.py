"""Gmail / Outlook OAuth (UJ-05): read-only scopes, signed state (CSRF), tokens encrypted at rest, refresh before use."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

import os
import time

import httpx
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.config import get_settings

if TYPE_CHECKING:
    from cryptography.fernet import Fernet

PROVIDERS: dict[str, dict[str, Any]] = {
    "gmail": {"auth": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
              "scope": "https://www.googleapis.com/auth/gmail.readonly", "id": "GOOGLE_CLIENT_ID", "secret": "GOOGLE_CLIENT_SECRET",
              "redirect": "GOOGLE_REDIRECT_URI", "extra": {"access_type": "offline", "prompt": "consent"}},
    "outlook": {"auth": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
                "token": "https://login.microsoftonline.com/common/oauth2/v2.0/token", "scope": "Mail.Read offline_access",
                "id": "MS_CLIENT_ID", "secret": "MS_CLIENT_SECRET", "redirect": "MS_REDIRECT_URI", "extra": {}},
}


def _env(name: str) -> str | None:
    """Spec 18 names the Gmail variables GMAIL_*; GOOGLE_* (the earlier name) is still accepted."""
    return os.getenv(name) or (os.getenv(name.replace("GOOGLE_", "GMAIL_", 1)) if name.startswith("GOOGLE_") else None)


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="oauth-state")


def _fernet() -> Fernet:
    from app.api.routes_admin import _fernet as f
    return f()


def configured(provider: str) -> bool:
    p = PROVIDERS[provider]
    return bool(_env(p["id"]) and _env(p["secret"]) and _env(p["redirect"]))


def authorize_url(provider: str, user_id: str) -> str:
    from urllib.parse import urlencode
    p = PROVIDERS[provider]
    q = {"client_id": _env(p["id"]), "redirect_uri": _env(p["redirect"]), "response_type": "code", "scope": p["scope"],
         "state": _signer().dumps({"u": user_id, "p": provider}), **p["extra"]}
    return f"{p['auth']}?{urlencode(q)}"


def check_state(state: str, provider: str) -> str:
    try:
        d = _signer().loads(state, max_age=900)
    except BadSignature:
        raise ValueError("Sign-in link expired or was tampered with. Please try again.") from None
    if d.get("p") != provider:
        raise ValueError("Sign-in state does not match the provider.")
    return str(d["u"])


def _token_request(provider: str, data: dict[str, Any]) -> dict[str, Any]:
    p = PROVIDERS[provider]
    r = httpx.post(p["token"], data={"client_id": _env(p["id"]), "client_secret": _env(p["secret"]), **data}, timeout=20)
    r.raise_for_status()
    reply: dict[str, Any] = r.json()
    return reply


def exchange_code(provider: str, code: str) -> dict[str, Any]:
    tok = _token_request(provider, {"code": code, "grant_type": "authorization_code", "redirect_uri": _env(PROVIDERS[provider]["redirect"])})
    if PROVIDERS[provider]["scope"].split()[0] not in tok.get("scope", PROVIDERS[provider]["scope"]):
        raise ValueError("The mailbox did not grant read access.")
    return seal(tok)


def seal(tok: dict[str, Any]) -> dict[str, Any]:
    """Store only ciphertext; the access token expiry is kept in clear for refresh decisions."""
    f = _fernet()
    return {"access": f.encrypt(tok["access_token"].encode()).decode(),
            "refresh": f.encrypt(tok["refresh_token"].encode()).decode() if tok.get("refresh_token") else None,
            "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 60, "scope": tok.get("scope")}


def access_token(provider: str, cfg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return a valid access token, refreshing it when expired. Returns (token, possibly-updated cfg)."""
    f = _fernet()
    if time.time() < cfg.get("expires_at", 0):
        return f.decrypt(cfg["access"].encode()).decode(), cfg
    if not cfg.get("refresh"):
        raise ValueError("Mailbox session expired; reconnect it in Settings.")
    tok = _token_request(provider, {"grant_type": "refresh_token", "refresh_token": f.decrypt(cfg["refresh"].encode()).decode()})
    tok.setdefault("refresh_token", f.decrypt(cfg["refresh"].encode()).decode())
    new = seal(tok)
    return tok["access_token"], new
