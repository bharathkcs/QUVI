"""Admin console "AI & connections" data: where the AI is used (switch and model per activity), credit left, and the
Gmail set-up. Every change is saved with the normal console config/secret endpoints, so it takes effect within seconds
(no environment edit, no redeploy). Imported at the end of routes_admin."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import runtime_config
from app.api.admin_session import Admin, admin
from app.api.routes_admin import api
from app.db import get_session
from app.models import Integration, LlmCall, SecretRow

BILLING_URL = "https://platform.openai.com/settings/organization/billing/overview"
USAGE_URL = "https://platform.openai.com/usage"
GOOGLE_CONSOLE_URL = "https://console.cloud.google.com/apis/credentials"
GMAIL_SECRETS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")


def _model_options() -> list[dict[str, Any]]:
    """Models with a price in config/model_costs.yaml (cost per million tokens), cheapest first."""
    from app.llm import costs

    rows = []
    for name in sorted((costs._table().get("models") or {})):
        p = costs.price(name)
        if p is not None:
            rows.append({"model": name, "input": p["input"], "output": p["output"]})
    return sorted(rows, key=lambda r: (r["input"] + r["output"], r["model"]))


def _activities(db: Session) -> list[dict[str, Any]]:
    from app.llm.activities import ACTIVITIES, truthy

    spent = dict(db.execute(select(LlmCall.purpose, func.coalesce(func.sum(LlmCall.cost_usd), 0.0)).group_by(LlmCall.purpose)).all())
    out = []
    for a in ACTIVITIES:
        cost = sum(float(v) for k, v in spent.items() if str(k or "").split(".", 1)[0] == a.key)
        out.append({"key": a.key, "label": a.label, "switch": a.switch, "on": truthy(runtime_config.get(db, a.switch)),
                    "when_off": a.when_off, "model": str(runtime_config.get(db, f"ai.activity_model.{a.key}") or ""),
                    "model_key": f"ai.activity_model.{a.key}", "cost_usd": round(cost, 4)})
    return out


def _credit(db: Session) -> dict[str, Any]:
    credit = float(runtime_config.get(db, "ai.credit_usd") or 0.0)
    since = str(runtime_config.get(db, "ai.credit_since") or "")
    stmt = select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0))
    if since:
        stmt = stmt.where(LlmCall.created_at >= datetime.fromisoformat(since).replace(tzinfo=timezone.utc))
    used = float(db.scalar(stmt) or 0.0)
    return {"credit_usd": credit, "since": since, "used_usd": round(used, 4),
            "left_usd": round(credit - used, 4) if credit > 0 else None, "billing_url": BILLING_URL, "usage_url": USAGE_URL,
            "note": "Counted from QUVI's own log of every AI call. Supplier web searches are billed by OpenAI per search "
                    "as well, so check the provider's billing page for the exact balance."}


def _gmail(db: Session, request: Request) -> dict[str, Any]:
    from app.agents.a1_intake import oauth

    stored = set(db.scalars(select(SecretRow.name).where(SecretRow.name.in_(GMAIL_SECRETS))))
    users = db.scalar(select(func.count()).select_from(Integration).where(Integration.provider == "gmail")) or 0
    return {"on": bool(runtime_config.get(db, "features.gmail_connect")), "configured": oauth.configured("gmail"),
            "secrets": [{"name": n, "state": "saved" if n in stored or runtime_config.env_value(n) else "missing"} for n in GMAIL_SECRETS],
            "redirect_uri": oauth.redirect_uri("gmail", str(request.base_url)), "google_console_url": GOOGLE_CONSOLE_URL,
            "past_days": runtime_config.get(db, "intake.gmail_backfill_days"), "connected_mailboxes": int(users)}


@api.get("/ai/setup", response_model=None)
def ai_setup(request: Request, a: Admin = Depends(admin), db: Session = Depends(get_session)) -> dict[str, Any]:
    return {"activities": _activities(db), "credit": _credit(db), "models": _model_options(), "gmail": _gmail(db, request)}
