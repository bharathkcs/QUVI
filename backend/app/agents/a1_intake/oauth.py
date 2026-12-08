"""Gmail / Outlook OAuth (UJ-05): read-only scopes, signed state (CSRF), tokens encrypted at rest, refresh before use."""
from __future__ import annotations
from typing import TYPE_CHECKING
from typing import Any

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


CALLBACK_PATH = "/api/v1/integrations/{provider}/callback"


def _one(name: str) -> str | None:
    """Admin console secret first (no redeploy), then the environment or .env."""
    from app import runtime_config
    from app.secret_store import console_secret

    return console_secret(name) or runtime_config.env_value(name) or None


def _env(name: str) -> str | None:
    """Spec 18 names the Gmail variables GMAIL_*; GOOGLE_* (the earlier name) is still accepted."""
    return _one(name) or (_one(name.replace("GOOGLE_", "GMAIL_", 1)) if name.startswith("GOOGLE_") else None)


def redirect_uri(provider: str, base_url: str = "") -> str:
    """The saved redirect URI, else this server's own callback address (what the admin registers at Google)."""
    saved = _env(PROVIDERS[provider]["redirect"])
    if saved:
        return saved
    base = base_url.rstrip("/")
    if base.startswith("http://") and not any(h in base for h in ("localhost", "127.0.0.1")):
        base = "https://" + base[len("http://"):]     # behind the hosting proxy the app sees http; Google needs https
    return base + CALLBACK_PATH.format(provider=provider)


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().session_secret, salt="oauth-state")


def _fernet() -> Fernet:
    from app.api.routes_admin import _fernet as f
    return f()


def configured(provider: str) -> bool:
    """Client id and secret are enough: the redirect URI defaults to this server's own callback."""
    p = PROVIDERS[provider]
    return bool(_env(p["id"]) and _env(p["secret"]))


def authorize_url(provider: str, user_id: str, base_url: str = "", login_hint: str = "") -> str:
    from urllib.parse import urlencode
    p = PROVIDERS[provider]
    redirect = redirect_uri(provider, base_url)
    q = {"client_id": _env(p["id"]), "redirect_uri": redirect, "response_type": "code", "scope": p["scope"],
         "state": _signer().dumps({"u": user_id, "p": provider, "r": redirect}), **p["extra"]}
    if login_hint:
        q["login_hint"] = login_hint
    return f"{p['auth']}?{urlencode(q)}"


def state_redirect(state: str) -> str | None:
    """The redirect URI the sign-in started with (Google requires the same one when the code is exchanged)."""
    try:
        r = _signer().loads(state, max_age=900).get("r")
    except BadSignature:
        return None
    return str(r) if r else None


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


def exchange_code(provider: str, code: str, redirect: str | None = None) -> dict[str, Any]:
    tok = _token_request(provider, {"code": code, "grant_type": "authorization_code",
                                    "redirect_uri": redirect or redirect_uri(provider)})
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
    try:
        tok = _token_request(provider, {"grant_type": "refresh_token", "refresh_token": f.decrypt(cfg["refresh"].encode()).decode()})
    except httpx.HTTPStatusError as e:   # invalid_grant: Google ended the sign-in (every 7 days for an app in test mode)
        raise ValueError("reconnect: Google asked you to sign in again") from e
    tok.setdefault("refresh_token", f.decrypt(cfg["refresh"].encode()).decode())
    new = seal(tok)
    return tok["access_token"], new
