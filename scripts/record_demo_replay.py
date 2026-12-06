"""X-04: record the demo project's model calls into data/replays/demo/ so the UI can show the "with AI" view
without a key (J-02).

No real model is called. Each call is answered by the hand-written golden fixture of the prompt's response
schema (backend/tests/prompts/fixtures/), so the recorded run is synthetic (_SYNTHETIC) and labelled so in RUN.json.
The agents' guards still check every recorded answer; anything a guard rejects falls back to the rules, exactly as
it would with a live model.

    backend/.venv/Scripts/python scripts/record_demo_replay.py        # from the repo root
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FIXTURES = BACKEND / "tests" / "prompts" / "fixtures"
REPLAY_ID = "demo"

_tmp = tempfile.mkdtemp(prefix="pdesk_record_")
os.environ.update({"DATABASE_URL": f"sqlite:///{_tmp}/record.db", "STORAGE_DIR": f"{_tmp}/storage", "OUTBOX_DIR": f"{_tmp}/outbox",
                   "SCHEDULER": "off", "LLM_MODE": "cloud", "LLM_REPLAY_ID": REPLAY_ID, "SESSION_SECRET": "record-only"})
sys.path.insert(0, str(BACKEND))


def fixture_responses() -> dict[str, dict]:
    """response-schema name -> the first golden fixture response for a prompt with that schema."""
    from app.llm import registry
    out: dict[str, dict] = {}
    for d in sorted(FIXTURES.iterdir()):
        if not d.is_dir():
            continue
        try:
            schema = registry.get(d.name).response_model or "text"
        except KeyError:
            continue
        case = json.loads(sorted(d.glob("*.json"))[0].read_text(encoding="utf-8"))
        out.setdefault(schema, case["response"])
    return out


def main() -> int:
    from sqlalchemy.orm import sessionmaker

    from app import services
    from app.db import get_engine, init_db
    from app.llm import replay, router
    from app.llm.router import Usage
    from app.models import User

    folder = replay.replay_dir(REPLAY_ID)
    if folder.exists():
        shutil.rmtree(folder)
    answers = fixture_responses()

    def fixture_transport(model, messages, response_model, params):
        name = response_model.__name__ if response_model is not None else "text"
        if name not in answers:
            raise router.LLMFailed(f"no golden fixture for schema {name}")
        return answers[name], Usage(800, 120)

    router.set_transport(replay.recording_transport(fixture_transport, REPLAY_ID), always_available=True)
    init_db()
    with sessionmaker(get_engine(), expire_on_commit=False)() as db:
        user = User(email="recorder@example.invalid", name="Synthetic recorder")
        db.add(user)
        db.flush()
        services.load_demo_project(db, user)
        db.commit()
    router.set_transport(None)
    calls = [p for p in folder.glob("*.json")]
    info = {"note": "_SYNTHETIC: recorded from the hand-written golden fixtures, not from a real model. Guards check every "
                    "answer; rejected answers fall back to the rules.",
            "recorded_on": date.today().isoformat(), "calls": len(calls),
            "schemas": sorted({json.loads(p.read_text(encoding="utf-8")).get("schema") or "text" for p in calls}),
            "tokens_in": sum(json.loads(p.read_text(encoding="utf-8"))["usage"]["tokens_in"] for p in calls),
            "tokens_out": sum(json.loads(p.read_text(encoding="utf-8"))["usage"]["tokens_out"] for p in calls)}
    (folder / "RUN.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"recorded {len(calls)} calls into {folder}")
    return 0 if calls else 1


if __name__ == "__main__":
    sys.exit(main())
