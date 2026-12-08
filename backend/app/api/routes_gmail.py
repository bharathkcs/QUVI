"""Connect your Gmail (Settings → Connections): status and the consent-then-sign-in step.

The admin console switches the whole feature on or off (features.gmail_connect) and holds the Google client id and
secret (console secrets GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET), so nothing needs an environment change or redeploy.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import runtime_config
from app.db import get_session
from app.deps import current_user
from app.models import AuditLog, Integration, User

router = APIRouter(prefix="/api/v1")

CONSENT_TEXT = ("QUVI may read my Gmail (read-only) and keep only supplier-related emails: quotes, bids, orders, invoices "
                "and delivery updates. Other email is skipped and not stored.")
PERSONAL_NOTE = ("While this app is in Google's test mode, Google ends the connection every 7 days. When that happens, "
                 "click Reconnect Gmail and sign in again; nothing already read is lost.")


class ConsentIn(BaseModel):
    agree: bool


def _gmail(db: Session, user: User) -> Integration | None:
    return db.scalar(select(Integration).where(Integration.user_id == user.id, Integration.provider == "gmail"))


@router.get("/integrations/gmail", response_model=None)
def gmail_status(user: User = Depends(current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
    from app.agents.a1_intake import gmail_sync, oauth

    return {"feature_on": bool(runtime_config.get(db, "features.gmail_connect")), "configured": oauth.configured("gmail"),
            "past_days": runtime_config.get(db, "intake.gmail_backfill_days"), "consent_text": CONSENT_TEXT,
            "personal_note": PERSONAL_NOTE, "mailbox": gmail_sync.status(_gmail(db, user))}


@router.post("/integrations/gmail/connect", response_model=None)
def gmail_connect(body: ConsentIn, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_session)) -> dict[str, str]:
    """Records the person's consent, then returns Google's sign-in address (Google itself asks for any code)."""
    from app.agents.a1_intake import oauth

    if not runtime_config.get(db, "features.gmail_connect"):
        raise HTTPException(403, "Connecting Gmail is switched off by your administrator.")
    if not body.agree:
        raise HTTPException(422, "Please tick the box to agree before connecting Gmail.")
    if not oauth.configured("gmail"):
        raise HTTPException(501, "Gmail sign-in is not set up yet. An administrator adds the Google client id and secret "
                                 "in the admin console (AI & connections → Gmail).")
    db.add(AuditLog(actor=user.email, action="gmail.consent", target=user.id, before=None, after={"text": CONSENT_TEXT}))
    db.commit()
    return {"authorize_url": oauth.authorize_url("gmail", user.id, str(request.base_url), login_hint=user.email)}


def connected_config(cfg: dict[str, Any], db: Session) -> tuple[dict[str, Any], str | None]:
    """After Google's sign-in: where to start reading new mail, and the queue of past days to read."""
    from datetime import datetime, timezone

    from app.agents.a1_intake import gmail_sync, oauth

    token, cfg = oauth.access_token("gmail", cfg)
    days = int(runtime_config.get(db, "intake.gmail_backfill_days") or 0)
    cursor, backfill = gmail_sync.start_state(token, days)
    account = gmail_sync.account(token)
    return {**cfg, "backfill": backfill, "account": account, "connected_at": datetime.now(timezone.utc).isoformat()}, cursor


# ------------------------------------------------------------------ Google / Microsoft sign-in (moved from routes_items)
@router.get("/integrations/{provider}/connect", response_model=None)
def oauth_connect(provider: str, user: User = Depends(current_user)) -> dict[str, str]:
    from app.agents.a1_intake import oauth

    if provider not in oauth.PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    if provider == "gmail":
        raise HTTPException(409, "Use Connect Gmail in Settings → Connections (it asks for your agreement first).")
    if not oauth.configured(provider):
        raise HTTPException(501, f"{provider} sign-in is not configured on this server (client id, secret and redirect URI in .env).")
    return {"authorize_url": oauth.authorize_url(provider, user.id)}


def gmail_ready(db: Session) -> bool:
    from app.agents.a1_intake import oauth
    return bool(runtime_config.get(db, "features.gmail_connect")) and oauth.configured("gmail")


@router.get("/integrations/{provider}/callback", response_model=None)
def oauth_callback(provider: str, code: str, state: str, user: User = Depends(current_user), db: Session = Depends(get_session)) -> RedirectResponse:
    import httpx

    from app.agents.a1_intake import oauth

    if provider not in oauth.PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    try:
        if oauth.check_state(state, provider) != user.id:
            raise ValueError("This sign-in was started by another user.")
        cfg = oauth.exchange_code(provider, code, oauth.state_redirect(state))
        cursor = None
        if provider == "gmail":
            cfg, cursor = connected_config(cfg, db)
    except (ValueError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e) if isinstance(e, ValueError) else "Google did not accept the sign-in. Please try again.") from e
    for old in db.scalars(select(Integration).where(Integration.user_id == user.id, Integration.provider == provider)):
        db.delete(old)
    db.add(Integration(user_id=user.id, provider=provider, config=cfg, cursor=cursor, status="connected"))
    db.commit()
    return RedirectResponse(f"/settings/?connected={provider}", status_code=303)
