"""R-05: two demo pipelines run at the same time on SQLite (WAL + busy_timeout) without 'database is locked'
or a 500; each finishes with its own A3 run. LLM is off, so no long model call sits inside a transaction."""
import threading

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import services
from app.db import get_engine, init_db
from app.models import AgentRun, Project, User


def _run(uid: str, out: dict, key: str) -> None:
    Session = sessionmaker(get_engine(), expire_on_commit=False)
    try:
        with Session() as db:
            user = db.get(User, uid)
            proj = services.load_demo_project(db, user)
            db.commit()
            out[key] = proj.id
    except Exception as e:                                   # recorded and asserted on below, never swallowed
        out[key] = e


def test_two_demo_pipelines_at_once():
    init_db()
    Session = sessionmaker(get_engine(), expire_on_commit=False)
    with Session() as db:
        users = [User(email=f"concurrency{i}@example.invalid", name=f"Synthetic {i}") for i in range(2)]
        db.add_all(users)
        db.commit()
        uids = [u.id for u in users]
    out: dict = {}
    threads = [threading.Thread(target=_run, args=(uids[i], out, f"t{i}")) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=300)
    errors = {k: v for k, v in out.items() if isinstance(v, Exception)}
    assert not errors, errors
    assert len(out) == 2 and out["t0"] != out["t1"]
    with Session() as db:
        for pid in out.values():
            assert db.get(Project, pid) is not None
            n = db.scalar(select(func.count()).select_from(AgentRun).where(AgentRun.project_id == pid, AgentRun.agent.like("A3%")))
            assert n >= 1
