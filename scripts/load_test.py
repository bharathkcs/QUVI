"""W9 / W13 load test: N concurrent users on the demo, standard library only (threads + http.client).

Each simulated user signs in with its own email (POST /api/v1/auth/login, AUTH_REQUIRED=true), loads its own demo project
(POST /api/v1/demo/load, which runs every agent with the LLM off), waits until every user is ready, then for --duration
seconds loops over the read endpoints the home and item screens use, with a think time between requests:

    package answer (home hero), packages, items, item risk, critical path, proof, ask

Latency (p50/p95/p99/max) and error rate are recorded per endpoint. A request is an error when it raises, times out or
returns a status >= 400. Users send their own X-Forwarded-For address, as they would arrive behind the deployment's proxy
(uvicorn --proxy-headers, see deploy/start.sh), so the per-IP login limit sees 50 people rather than one.

Usage (from the repo root):
    python scripts/load_test.py --base-url http://127.0.0.1:8000                     an already running API
    python scripts/load_test.py --serve sqlite                                      start uvicorn on a fresh SQLite file
    python scripts/load_test.py --serve postgresql+psycopg://u:p@127.0.0.1:55432/db start uvicorn on that (empty) database
Options: --users 50 --duration 120 --think 0.5:1.5 --pipeline-runs 3 --workers 1 --json out.json --label before

--serve sets LLM_MODE=off, AUTH_REQUIRED=true, SCHEDULER=off, PDESK_ENV_FILE=none (a local .env is never read), runs
`alembic upgrade head`, then uvicorn. It never calls a real model.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
PASSWORD = "load-test-pass-2026"          # synthetic accounts created on a throwaway database only
ASK_MIN_INTERVAL_S = 4.0                  # keeps each user under the 20/min ask limit (app.security.limits)
REQUEST_TIMEOUT_S = 120.0
SETUP_TIMEOUT_S = 900.0                   # demo load: on SQLite the server runs them one at a time, so 50 at once queue
ASK_QUESTIONS = ("Why not Vendor B?", "Which vendor excluded freight?", "Does the warranty comply?",
                 "What is the lead time for the switchgear?", "Which items are at risk of arriving late?")
# Raised when a reused keep-alive socket was already closed by the server (Windows: WinError 10053/10054).
STALE_CONNECTION_ERRORS = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, http.client.RemoteDisconnected)
READ_ENDPOINTS = ("answer", "packages", "items", "item_risk", "critical_path", "proof", "ask")


# ------------------------------------------------------------------------------------------- stats
class Stats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.samples: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, int] = defaultdict(int)
        self.error_kinds: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def add(self, name: str, ms: float, ok: bool, kind: str = "") -> None:
        with self._lock:
            self.samples[name].append(ms)
            if not ok:
                self.errors[name] += 1
                self.error_kinds[name][kind] += 1

    def table(self) -> list[dict[str, Any]]:
        rows = []
        with self._lock:
            for k in sorted(self.samples):
                xs = sorted(self.samples[k])
                rows.append({"endpoint": k, "count": len(xs), "errors": self.errors.get(k, 0),
                             "error_rate": self.errors.get(k, 0) / len(xs), "p50": pct(xs, 50), "p95": pct(xs, 95),
                             "p99": pct(xs, 99), "max": xs[-1], "error_kinds": dict(self.error_kinds.get(k, {}))})
        return rows


def pct(sorted_xs: list[float], p: float) -> float:
    """Nearest-rank percentile of an already sorted list."""
    if not sorted_xs:
        return 0.0
    rank = max(1, min(len(sorted_xs), int(-(-p * len(sorted_xs) // 100))))
    return sorted_xs[rank - 1]


# ------------------------------------------------------------------------------------------- client
class Client:
    """One keep-alive connection and one session cookie per simulated user."""

    def __init__(self, base_url: str, forwarded_for: str) -> None:
        u = urllib.parse.urlsplit(base_url)
        self.host, self.port = u.hostname or "127.0.0.1", u.port or 80
        self.forwarded_for = forwarded_for
        self.cookie = ""
        self.conn: http.client.HTTPConnection | None = None
        self.stale_retries = 0                # requests resent once after the server closed an idle keep-alive socket

    def request(self, method: str, path: str, body: Any = None, timeout: float = REQUEST_TIMEOUT_S) -> tuple[int, Any]:
        headers = {"Accept": "application/json", "X-Forwarded-For": self.forwarded_for}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.cookie:
            headers["Cookie"] = self.cookie
        reused = self.conn is not None and self.conn.sock is not None
        try:
            resp, raw = self._send(method, path, data, headers, timeout)
        except STALE_CONNECTION_ERRORS:
            self._drop()
            if not reused:
                raise
            # The server closed the idle keep-alive socket (uvicorn: 5 s idle, e.g. while users wait at the setup
            # barrier) before this request reached it; like browsers and urllib3, resend once on a fresh connection.
            self.stale_retries += 1
            try:
                resp, raw = self._send(method, path, data, headers, timeout)
            except (OSError, http.client.HTTPException):
                self._drop()
                raise
        except (OSError, http.client.HTTPException):
            self._drop()
            raise
        for k, v in resp.getheaders():
            if k.lower() == "set-cookie" and v.startswith("pd_uid="):
                self.cookie = v.split(";", 1)[0]
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = None
        return resp.status, parsed

    def _send(self, method: str, path: str, data: bytes | None, headers: dict[str, str],
              timeout: float) -> tuple[http.client.HTTPResponse, bytes]:
        if self.conn is None:
            self.conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        self.conn.timeout = timeout
        if self.conn.sock is not None:
            self.conn.sock.settimeout(timeout)
        self.conn.request(method, path, body=data, headers=headers)
        resp = self.conn.getresponse()
        return resp, resp.read()

    def _drop(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.conn = None


def timed(stats: Stats, name: str, client: Client, method: str, path: str, body: Any = None,
          timeout: float = REQUEST_TIMEOUT_S) -> tuple[int, Any]:
    t0 = time.perf_counter()
    try:
        status, data = client.request(method, path, body, timeout)
    except (OSError, http.client.HTTPException) as e:
        stats.add(name, (time.perf_counter() - t0) * 1000, False, type(e).__name__)
        return 0, None
    stats.add(name, (time.perf_counter() - t0) * 1000, status < 400, str(status) if status >= 400 else "")
    return status, data


# ------------------------------------------------------------------------------------------- user
class User(threading.Thread):
    def __init__(self, idx: int, args: argparse.Namespace, run_tag: str, stats: Stats, setup_stats: Stats,
                 ready: threading.Barrier, stop_at: list[float]) -> None:
        super().__init__(daemon=True, name=f"user-{idx}")
        self.idx, self.args, self.stats, self.setup_stats = idx, args, stats, setup_stats
        self.ready, self.stop_at = ready, stop_at
        self.email = f"load-{run_tag}-{idx}@example.com"
        self.client = Client(args.base_url, f"10.77.{idx // 250}.{idx % 250 + 1}")
        self.rng = random.Random(idx)
        self.ok_setup = False
        self.pid = ""
        self.packages: list[str] = []
        self.risk_items: list[str] = []
        self.last_ask = 0.0

    def setup(self) -> None:
        st, _ = timed(self.setup_stats, "login", self.client, "POST", "/api/v1/auth/login",
                      {"email": self.email, "password": PASSWORD})
        if st != 200:
            return
        st, demo = timed(self.setup_stats, "demo_load (all users at once)", self.client, "POST", f"/api/v1/demo/load?mode={self.args.demo_mode}",
                         timeout=SETUP_TIMEOUT_S)
        if st != 200 or not demo:
            return
        self.pid = demo["project_id"]
        st, pk = self.client.request("GET", f"/api/v1/projects/{self.pid}/packages")
        st2, items = self.client.request("GET", f"/api/v1/projects/{self.pid}/items")
        if st != 200 or st2 != 200:
            return
        self.packages = [p["id"] for p in pk]
        self.risk_items = [i["id"] for i in items if i.get("risk") and i.get("required_on_site")]
        self.ok_setup = bool(self.packages and self.risk_items)

    def run(self) -> None:
        try:
            self.setup()
        except (OSError, http.client.HTTPException) as e:
            self.setup_stats.add("setup exception", 0.0, False, type(e).__name__)
        finally:
            try:
                self.ready.wait()
            except threading.BrokenBarrierError:
                return
        if not self.ok_setup:
            return
        time.sleep(self.args.settle)   # background work started by the demo load (Ask index builds) finishes first
        i = self.rng.randrange(len(READ_ENDPOINTS))
        lo, hi = self.args.think
        while time.monotonic() < self.stop_at[0]:
            self.hit(READ_ENDPOINTS[i % len(READ_ENDPOINTS)])
            i += 1
            time.sleep(self.rng.uniform(lo, hi))

    def hit(self, name: str) -> None:
        c, pid = self.client, self.pid
        if name == "answer":
            timed(self.stats, "GET /packages/{id}/answer", c, "GET", f"/api/v1/packages/{self.rng.choice(self.packages)}/answer")
        elif name == "packages":
            timed(self.stats, "GET /projects/{id}/packages", c, "GET", f"/api/v1/projects/{pid}/packages")
        elif name == "items":
            timed(self.stats, "GET /projects/{id}/items", c, "GET", f"/api/v1/projects/{pid}/items")
        elif name == "item_risk":
            timed(self.stats, "GET /items/{id}/risk", c, "GET", f"/api/v1/items/{self.rng.choice(self.risk_items)}/risk")
        elif name == "critical_path":
            timed(self.stats, "GET /projects/{id}/critical-path", c, "GET", f"/api/v1/projects/{pid}/critical-path")
        elif name == "proof":
            timed(self.stats, "GET /proof", c, "GET", "/api/v1/proof")
        elif name == "ask" and time.monotonic() - self.last_ask >= ASK_MIN_INTERVAL_S:
            self.last_ask = time.monotonic()
            timed(self.stats, "POST /ask", c, "POST", "/api/v1/ask",
                  {"project_id": pid, "question": self.rng.choice(ASK_QUESTIONS)})


# ------------------------------------------------------------------------------------------- pipeline
def measure_pipeline(base_url: str, run_tag: str, runs: int) -> list[float]:
    """Agent pipeline end to end, unloaded: one user, POST /demo/load (every agent, LLM off) `runs` times in a row."""
    c = Client(base_url, "10.78.0.1")
    st, _ = c.request("POST", "/api/v1/auth/login", {"email": f"pipeline-{run_tag}@example.com", "password": PASSWORD})
    if st != 200:
        raise SystemExit(f"pipeline login failed: HTTP {st}")
    out = []
    for _ in range(runs):
        t0 = time.perf_counter()
        st, body = c.request("POST", "/api/v1/demo/load?mode=live")
        if st != 200:
            raise SystemExit(f"demo load failed: HTTP {st} {body}")
        out.append((time.perf_counter() - t0) * 1000)
    return out


# ------------------------------------------------------------------------------------------- server
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def backend_python() -> str:
    venv = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.exists() else sys.executable


def serve(db: str, workers: int) -> tuple[subprocess.Popen, str, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="pdesk_load_"))
    url = f"sqlite:///{(tmp / 'load.db').as_posix()}" if db == "sqlite" else db
    env = {**os.environ, "DATABASE_URL": url, "LLM_MODE": "off", "AUTH_REQUIRED": "true", "SCHEDULER": "off",
           "PDESK_ENV_FILE": "none", "SESSION_SECRET": secrets.token_hex(32), "STORAGE_DIR": str(tmp / "storage"),
           "OUTBOX_DIR": str(tmp / "outbox"), "DEMO_TEMPLATE": "on", "LOG_LEVEL": "WARNING", "APP_ENV": "dev"}
    py = backend_python()
    mig = subprocess.run([py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=300)
    if mig.returncode != 0:
        raise SystemExit(f"alembic upgrade failed:\n{mig.stderr[-3000:]}")
    port = free_port()
    log = open(tmp / "uvicorn.log", "w", encoding="utf-8")
    proc = subprocess.Popen([py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                             "--workers", str(workers), "--no-access-log", "--log-level", "warning",
                             "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"],
                            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"uvicorn exited early; see {tmp / 'uvicorn.log'}")
        try:
            if Client(base, "127.0.0.1").request("GET", "/healthz")[0] == 200:
                return proc, base, tmp
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.5)
    proc.terminate()
    raise SystemExit("uvicorn did not become healthy in 120 s")


# ------------------------------------------------------------------------------------------- report
def md_table(rows: list[dict[str, Any]]) -> str:
    lines = ["| Endpoint | Requests | Errors | Error rate | p50 ms | p95 ms | p99 ms | Max ms |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['endpoint']} | {r['count']} | {r['errors']} | {r['error_rate']:.2%} | {r['p50']:.0f} | "
                     f"{r['p95']:.0f} | {r['p99']:.0f} | {r['max']:.0f} |")
    return "\n".join(lines)


def aggregate(stats: Stats) -> dict[str, Any]:
    xs = sorted(x for v in stats.samples.values() for x in v)
    errs = sum(stats.errors.values())
    return {"endpoint": "All reads", "count": len(xs), "errors": errs, "error_rate": errs / len(xs) if xs else 0.0,
            "p50": pct(xs, 50), "p95": pct(xs, 95), "p99": pct(xs, 99), "max": xs[-1] if xs else 0.0, "error_kinds": {}}


def parse_think(s: str) -> tuple[float, float]:
    lo, _, hi = s.partition(":")
    a, b = float(lo), float(hi or lo)
    if a < 0 or b < a:
        raise argparse.ArgumentTypeError("think must be lo:hi seconds with 0 <= lo <= hi")
    return a, b


def run(args: argparse.Namespace) -> int:
    run_tag = secrets.token_hex(3)
    pipeline = measure_pipeline(args.base_url, run_tag, args.pipeline_runs) if args.pipeline_runs else []
    if pipeline:
        print("pipeline (unloaded demo load, ms): " + ", ".join(f"{x:.0f}" for x in pipeline), flush=True)

    stats, setup_stats = Stats(), Stats()
    ready = threading.Barrier(args.users + 1)
    stop_at = [float("inf")]
    users = [User(i, args, run_tag, stats, setup_stats, ready, stop_at) for i in range(args.users)]
    t_setup = time.perf_counter()
    for u in users:
        u.start()
    ready.wait()
    setup_s = time.perf_counter() - t_setup
    active = sum(u.ok_setup for u in users)
    print(f"setup: {active}/{args.users} users ready in {setup_s:.1f} s", flush=True)
    t0 = time.monotonic() + args.settle
    stop_at[0] = t0 + args.duration
    for u in users:
        u.join(args.duration + REQUEST_TIMEOUT_S + 30)
    elapsed = time.monotonic() - t0

    rows, setup_rows, agg = stats.table(), setup_stats.table(), aggregate(stats)
    print(f"\nread phase: {elapsed:.0f} s, {active} users, think {args.think[0]}-{args.think[1]} s, "
          f"{agg['count'] / max(elapsed, 1e-6):.1f} req/s\n")
    print(md_table([*rows, agg]) if rows else "(no read requests: no user finished setup)")
    print("\nsetup phase (all users at once):\n")
    print(md_table(setup_rows))
    stale = sum(u.client.stale_retries for u in users)
    print(f"\nrequests resent once on a fresh connection after an idle keep-alive close: {stale}")
    for r in [*rows, *setup_rows]:
        if r["error_kinds"]:
            print(f"errors {r['endpoint']}: {r['error_kinds']}")
    if args.json:
        Path(args.json).write_text(json.dumps({
            "label": args.label, "serve": args.serve.split("@")[-1] if args.serve else args.base_url,
            "workers": args.workers, "users": args.users, "active_users": active, "duration_s": elapsed,
            "think_s": list(args.think), "setup_s": setup_s, "pipeline_ms": pipeline, "stale_keepalive_retries": stale,
            "reads": rows, "all_reads": agg,
            "setup": setup_rows}, indent=2), encoding="utf-8")
    return 0 if active == args.users and agg["errors"] == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--serve", default="", help="'sqlite' or a SQLAlchemy URL of an empty database")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--users", type=int, default=50)
    ap.add_argument("--duration", type=float, default=120.0)
    ap.add_argument("--think", type=parse_think, default=(0.5, 1.5), help="seconds between a user's requests, lo:hi")
    ap.add_argument("--demo-mode", choices=("recorded", "live"), default="recorded",
                    help="recorded = what 'Try the sample project' does (copy of a prebuilt template); live = every agent runs")
    ap.add_argument("--settle", type=float, default=15.0,
                    help="seconds between 'all users ready' and the read phase (lets the post-load Ask index builds finish)")
    ap.add_argument("--pipeline-runs", type=int, default=3)
    ap.add_argument("--json", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--keep", action="store_true", help="keep the --serve state folder (database, storage, server log)")
    args = ap.parse_args()
    if bool(args.base_url) == bool(args.serve):
        ap.error("give exactly one of --base-url or --serve")
    proc, tmp = None, None
    if args.serve:
        proc, args.base_url, tmp = serve(args.serve, args.workers)
        print(f"server: {args.base_url} (workers={args.workers}, state in {tmp})", flush=True)
    try:
        return run(args)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(30)
        if tmp is not None and not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)   # only the folder this run created for its throwaway server


if __name__ == "__main__":
    sys.exit(main())
