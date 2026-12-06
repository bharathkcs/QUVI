"""Smoke test a running QUVI (W9): any base URL, e.g. the local container or a staging host.

    python scripts/smoke_deploy.py --base-url http://localhost:8000
    python scripts/smoke_deploy.py --base-url http://localhost:8000 --report reports/docker.md

Steps: liveness and readiness, sign in through the one-screen login (a new synthetic email creates the account), load the
demo project (recorded run, no AI key), then the key endpoints a reviewer's first minutes depend on, checking that the
answer hero has real data and the proof page has the sealed evidence. Exit code 0 only when every step passes.
Only synthetic data is created (`smoke-<random>@example.com`); nothing is deleted.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

API = "/api/v1"
TIMEOUT_SECONDS = 120.0
DEMO_TIMEOUT_SECONDS = 300.0
SMOKE_PIN_LENGTH = 12


@dataclass(frozen=True)
class Step:
    name: str
    ok: bool
    status: int | None
    ms: int
    detail: str = ""


class SmokeError(AssertionError):
    """A check on a response body failed."""


def _rows(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("items", "results", "data"):
            if isinstance(body.get(key), list):
                return list(body[key])
    raise SmokeError(f"expected a list, got {type(body).__name__}")


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise SmokeError(message)


class Smoke:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.steps: list[Step] = []
        self.ctx: dict[str, Any] = {}

    def run(self, name: str, method: str, path: str, check: Callable[[httpx.Response], None] | None = None,
            *, expect: int = 200, **kw: Any) -> httpx.Response | None:
        started = time.perf_counter()
        try:
            resp = self.client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            self.steps.append(Step(name, False, None, int((time.perf_counter() - started) * 1000), type(exc).__name__))
            return None
        ms = int((time.perf_counter() - started) * 1000)
        try:
            _require(resp.status_code == expect, f"expected HTTP {expect}, got {resp.status_code}: {resp.text[:200]}")
            if check:
                check(resp)
        except (SmokeError, ValueError, KeyError, TypeError) as exc:
            self.steps.append(Step(name, False, resp.status_code, ms, str(exc)[:300]))
            return None
        self.steps.append(Step(name, True, resp.status_code, ms))
        return resp

    @property
    def passed(self) -> bool:
        return bool(self.steps) and all(s.ok for s in self.steps)


# ------------------------------------------------------------------ checks
def _check_ready(r: httpx.Response) -> None:
    _require(r.json().get("status") == "ready", f"not ready: {r.json()}")


def _check_answer(r: httpx.Response) -> None:
    body = r.json()
    _require(bool(body.get("answer_text")), "answer hero has no answer_text")
    _require(isinstance(body.get("can_award"), bool), "answer hero has no can_award flag")
    _require(body.get("primary_action") in ("award", "send_clarification"), "answer hero has no primary action")
    _require(bool(body.get("run_id")), "answer hero is not linked to an agent run")
    if body["can_award"]:
        _require(bool(body.get("vendor")) and body.get("leveled_total") is not None, "award answer without vendor/total")


def _check_proof(r: httpx.Response) -> None:
    body = r.json()
    _require(body.get("status") != "not_generated", "proof.json was not generated (run scripts/eval_all.py)")
    _require(bool(body.get("seals")), "proof has no seals")
    _require(bool(body.get("blind_run")) or bool(body.get("metrics")), "proof has no blind-run metrics")


def _check_audit(r: httpx.Response) -> None:
    body = r.json()
    _require(body.get("ok", body.get("valid", True)) is not False, f"audit chain broken: {body}")


# ------------------------------------------------------------------ flow
def _login(s: Smoke) -> bool:
    email = os.getenv("SMOKE_EMAIL") or f"smoke-{secrets.token_hex(4)}@example.com"
    password = os.getenv("SMOKE_PASSWORD") or secrets.token_urlsafe(SMOKE_PIN_LENGTH)
    r = s.run("login (new email creates the account)", "POST", f"{API}/auth/login", json={"email": email, "password": password})
    if r is None:
        return False
    return s.run("who am I", "GET", f"{API}/me", lambda resp: _require(resp.json().get("email") == email, "wrong user")) is not None


def _load_demo(s: Smoke) -> str | None:
    r = s.run("load demo (recorded run)", "POST", f"{API}/demo/load", params={"mode": "recorded"}, timeout=DEMO_TIMEOUT_SECONDS,
              check=lambda resp: _require(bool(resp.json().get("project_id")), "no project id"))
    return None if r is None else str(r.json()["project_id"])


def _first_answer_package(s: Smoke, pid: str) -> str | None:
    r = s.run("project packages", "GET", f"{API}/projects/{pid}/packages", lambda resp: _require(bool(_rows(resp.json())), "no packages"))
    if r is None:
        return None
    for pkg in _rows(r.json()):
        if s.client.get(f"{API}/packages/{pkg['id']}/answer").status_code == 200:
            return str(pkg["id"])
    s.steps.append(Step("a package with a bid comparison", False, None, 0, "no package has an A3 answer"))
    return None


def _project_steps(s: Smoke, pid: str) -> None:
    s.run("projects list", "GET", f"{API}/projects", lambda r: _require(any(p.get("id") == pid for p in _rows(r.json())), "demo missing"))
    s.run("project detail", "GET", f"{API}/projects/{pid}")
    items = s.run("project items", "GET", f"{API}/projects/{pid}/items", lambda r: _require(bool(_rows(r.json())), "no items"))
    s.run("critical path", "GET", f"{API}/projects/{pid}/critical-path")
    s.run("alerts", "GET", f"{API}/alerts", params={"project_id": pid})
    s.run("pending decisions", "GET", f"{API}/decisions/pending", params={"project_id": pid})
    if items is not None:
        item_id = _rows(items.json())[0]["id"]
        s.run("item delivery risk", "GET", f"{API}/items/{item_id}/risk")
        s.run("item lead time", "GET", f"{API}/items/{item_id}/lead-time")
    pkg = _first_answer_package(s, pid)
    if pkg is not None:
        s.run("answer hero", "GET", f"{API}/packages/{pkg}/answer", _check_answer)
        s.run("bid leveling", "GET", f"{API}/packages/{pkg}/leveling")
        s.run("leveling waterfall", "GET", f"{API}/packages/{pkg}/leveling/waterfall",
              lambda r: _require(bool(r.json().get("vendors")), "waterfall has no vendors"))


def run_smoke(client: httpx.Client) -> Smoke:
    s = Smoke(client)
    s.run("liveness /healthz", "GET", "/healthz")
    s.run("readiness /readyz", "GET", "/readyz", _check_ready)
    s.run("web UI served at /", "GET", "/", lambda r: _require("text/html" in r.headers.get("content-type", ""), "no HTML at /"))
    if not _login(s):
        return s
    pid = _load_demo(s)
    if pid is not None:
        _project_steps(s, pid)
    s.run("proof page data", "GET", f"{API}/proof", _check_proof)
    s.run("audit chain verifies", "GET", f"{API}/audit/verify", _check_audit)
    return s


def report_markdown(s: Smoke, base_url: str) -> str:
    lines = [f"## Smoke test against `{base_url}`", "", f"Result: **{'PASS' if s.passed else 'FAIL'}** "
             f"({sum(x.ok for x in s.steps)}/{len(s.steps)} steps)", "", "| Step | Result | HTTP | ms | Detail |", "|---|---|---|---|---|"]
    lines += [f"| {x.name} | {'ok' if x.ok else 'FAIL'} | {x.status or '-'} | {x.ms} | {x.detail.replace('|', '/')} |" for x in s.steps]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=os.getenv("SMOKE_BASE_URL", "http://localhost:8000"))
    parser.add_argument("--report", help="append a markdown table of the run to this file")
    ns = parser.parse_args(argv)
    with httpx.Client(base_url=ns.base_url.rstrip("/"), timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
        result = run_smoke(client)
    text = report_markdown(result, ns.base_url)
    sys.stdout.write(text)
    if ns.report:
        with Path(ns.report).open("a", encoding="utf-8") as fh:
            fh.write("\n" + text)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
