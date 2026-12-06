"""HANDOFF 2.B: one boot request instead of a waterfall.

The UI used to ask, one after the other: runtime config + session, then strings, then projects, then announcements.
On a phone each round trip cost a few hundred milliseconds before anything could be drawn. `GET /bootstrap` returns
all of it in one response, built from the same handlers, so the shapes are identical to the single calls."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api import routes_agents, routes_auth, routes_core
from app.db import get_session
from app.deps import optional_user

router = APIRouter(prefix="/api/v1")
LANGS = ("en", "ta", "hi")


@router.get("/bootstrap", response_model=None)
def bootstrap(response: Response, lang: str = Query("en"), project_id: str | None = None,
              pd_uid: str | None = Cookie(default=None), db: Session = Depends(get_session)) -> dict[str, Any]:
    """Runtime config, session, strings, projects and announcements in one call. Signed-out visitors get the public
    parts and an empty project list (never an error), so the landing page can use the same request."""
    user = optional_user(pd_uid, db)
    projects: list[Any] = []
    if user is not None:
        projects = routes_core.list_projects(response, None, None, user, db)
    response.headers["Cache-Control"] = "no-store"
    return {
        "runtime_config": routes_agents.runtime(db),
        "session": routes_auth.session_state(user),
        "i18n": routes_agents.i18n(lang if lang in LANGS else "en", db),
        "projects": projects,
        "announcements": routes_agents.active_announcements(project_id, db),
    }
