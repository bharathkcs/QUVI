"""Guest demo: "Try the sample project, no sign-up".

A guest is a temporary account (email on GUEST_DOMAIN, no password, so it can never be signed in to with the login form)
that is a VIEWER of one shared, preloaded sample project. Guests may read everything; anything that sends data (including
questions to the assistant) is refused here, for any project and any route, on top of the per-project viewer rule in `roles`.
"""
from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth import roles
from app.models import Project, ProjectMember, User

GUEST_DOMAIN = "guest.quvi.local"
HOST_EMAIL = f"demo-host@{GUEST_DOMAIN}"
GUEST_NAME = "Guest"
SESSION_HOURS = 24
READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
STARTS_PER_IP_PER_HOUR = 10
HOUR_S = 3600

READ_ONLY_MESSAGE = "This is a read-only demo. Create a free account to ask questions, upload bids and make changes."
EXPIRED_MESSAGE = "Your demo session has ended. Open the home page and choose Try the sample project again."
GUEST_EMAIL_MESSAGE = "This address is reserved for the demo."

_project_lock = threading.Lock()
BuildFn = Callable[[Session, User], str]   # loads the sample project for a user, returns its id


def is_guest_email(email: str) -> bool:
    return email.strip().lower().endswith("@" + GUEST_DOMAIN)


def is_guest(user: User) -> bool:
    return is_guest_email(user.email)


def _as_utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def expired(user: User, now: datetime | None = None) -> bool:
    at = now or datetime.now(timezone.utc)
    return _as_utc(user.created_at) + timedelta(hours=SESSION_HOURS) < at


def enforce(user: User, request: Request) -> None:
    """Called for every signed-in request. Does nothing for normal accounts."""
    if not is_guest(user):
        return
    if expired(user):
        raise HTTPException(401, EXPIRED_MESSAGE)
    if request.method.upper() not in READ_METHODS:   # nothing is sent: not even a question or a what-if preview
        raise HTTPException(403, READ_ONLY_MESSAGE)


def start_allowed(ip_key: str) -> tuple[bool, int]:
    return ratelimit.hit(f"guest-start:{ip_key}", STARTS_PER_IP_PER_HOUR, HOUR_S)


def host_user(db: Session) -> User:
    """The system account that owns the shared sample project (no password: it can never sign in)."""
    host = db.scalar(select(User).where(User.email == HOST_EMAIL))
    if host is None:
        host = User(name="QUVI demo", email=HOST_EMAIL)
        db.add(host)
        db.commit()
    return host


def shared_project(db: Session, host: User) -> Project | None:
    return db.scalar(select(Project).where(Project.created_by == host.id, Project.archived.is_(False))
                     .order_by(Project.created_at.desc()).limit(1))


def ensure_shared_project(db: Session, build: BuildFn) -> Project:
    """The shared sample project, built once (by `build`, which loads the sample for the host) and reused after."""
    host = host_user(db)
    found = shared_project(db, host)
    if found is not None:
        return found
    with _project_lock:
        found = shared_project(db, host)
        if found is None:
            project_id = build(db, host)
            found = db.get(Project, project_id)
        if found is None:
            raise HTTPException(503, "The sample project is not ready yet. Please try again in a minute.")
        return found


def create_guest(db: Session, project: Project) -> User:
    guest = User(name=GUEST_NAME, email=f"guest-{secrets.token_hex(8)}@{GUEST_DOMAIN}", notify_channels=["dashboard"])
    db.add(guest)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=guest.id, role=roles.VIEWER))
    db.commit()
    return guest

