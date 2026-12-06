"""One command to run QUVI locally:  python run.py

Creates backend/.venv, installs requirements.txt, installs and builds the web app (needs Node 20+),
creates a local .env if missing (SQLite, local files, AI off), runs database migrations, starts the app and opens
http://127.0.0.1:8000 in your browser. Re-running skips steps that are already done."""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND, WEB = ROOT / "backend", ROOT / "web"
VENV = BACKEND / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PORT = int(os.getenv("PORT", "8000"))
URL = f"http://127.0.0.1:{PORT}"
# Local settings: no Docker services needed. See .env.example for every option (Postgres, Redis, S3, AI keys).
LOCAL_ENV = """APP_ENV=development
STORAGE_BACKEND=local
LLM_MODE=off
SESSION_SECRET={secret}
"""


def step(msg: str) -> None:
    print(f"\n==> {msg}", flush=True)


def run(cmd: list[str], cwd: Path = ROOT) -> None:
    subprocess.run(cmd, cwd=cwd, check=True, shell=os.name == "nt" and cmd[0] in ("npm", "npx"))


def main() -> None:
    if sys.version_info < (3, 12):
        sys.exit("QUVI needs Python 3.12 or newer.")
    if not PY.exists():
        step("Creating Python virtual environment (backend/.venv)")
        run([sys.executable, "-m", "venv", str(VENV)])
    step("Installing Python packages (requirements.txt)")
    run([str(PY), "-m", "pip", "install", "-q", "--upgrade", "pip"])
    run([str(PY), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")])

    if not (ROOT / ".env").exists():
        step("Creating a local .env (SQLite database, local files, AI off: no keys needed)")
        (ROOT / ".env").write_text(LOCAL_ENV.format(secret=secrets.token_hex(32)), encoding="utf-8")

    if shutil.which("npm") is None:
        sys.exit("Node.js 20+ is needed to build the web app: install it from https://nodejs.org and run again.")
    if not (WEB / "node_modules").exists():
        step("Installing web packages (npm ci)")
        run(["npm", "ci"], cwd=WEB)
    step("Building the web app")
    run(["npm", "run", "build"], cwd=WEB)

    step("Preparing the database")
    run([str(PY), "-m", "alembic", "upgrade", "head"], cwd=BACKEND)

    def open_when_ready() -> None:
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{URL}/readyz", timeout=2)  # noqa: S310 - fixed local URL
                print(f"\nQUVI is running at {URL}  (Ctrl+C to stop)", flush=True)
                webbrowser.open(URL)
                return
            except OSError:
                time.sleep(1)

    threading.Thread(target=open_when_ready, daemon=True).start()
    step(f"Starting QUVI on {URL}")
    try:
        run([str(PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)], cwd=BACKEND)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
