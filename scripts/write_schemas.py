"""Write the JSON Schemas of the stateless specialist tools to docs/schemas/*.json (TRACK03 Step 5).

    python scripts/write_schemas.py

The same schemas are served at GET /api/v1/schemas; tests/test_step5_stateless.py fails when the files are stale."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("PDESK_ENV_FILE", "none")

from app.agents.public_schemas import all_schemas  # noqa: E402

OUT = ROOT / "docs" / "schemas"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for name, schema in all_schemas().items():
        (OUT / f"{name}.json").write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {len(all_schemas())} schemas to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
