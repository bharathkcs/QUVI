"""W9: static validation of the deploy configs (Docker is not available on every dev machine; CI builds the image)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.main import app

REPO = Path(__file__).resolve().parents[2]
SECRET_ENV = re.compile(r"\b(SESSION_SECRET|ADMIN_URL_TOKEN|[A-Z_]*API_KEY|SENTRY_DSN|METRICS_TOKEN|[A-Z_]*PASSWORD)=\S", re.I)


def _dockerfile(name: str = "Dockerfile") -> list[str]:
    text = (REPO / name).read_text(encoding="utf-8")
    return [ln.strip() for ln in text.replace("\\\n", " ").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _yaml(name: str) -> Any:
    return yaml.safe_load((REPO / name).read_text(encoding="utf-8"))


def _serves(path: str) -> bool:
    """FastAPI >= 0.16x nests included routers, so ask the app itself instead of walking app.routes."""
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        return client.get(path).status_code == 200


@pytest.mark.parametrize("name", ["Dockerfile", "backend/Dockerfile"])
def test_dockerfile_runs_non_root_with_healthcheck_and_entrypoint(name):
    lines = _dockerfile(name)
    users = [ln.split(None, 1)[1] for ln in lines if ln.startswith("USER ")]
    if users:
        assert users[-1].split(":")[0] not in ("root", "0")
    else:  # root start (to own a root-mounted volume), then the entrypoint drops to the app user before anything runs
        script = (REPO / "deploy" / "start.sh").read_text(encoding="utf-8")
        drop = script.index("exec setpriv --reuid=\"$APP_USER\"")
        migrate = script.index("python3 -m alembic upgrade head")
        assert "APP_USER=app" in script and drop < migrate < script.index("exec python3 -m uvicorn")
    health = next(ln for ln in lines if ln.startswith("HEALTHCHECK "))
    assert "/healthz" in health
    assert any(ln.startswith("ENTRYPOINT") and "/srv/deploy/start.sh" in ln for ln in lines)
    assert any(ln.startswith("STOPSIGNAL SIGTERM") for ln in lines)
    assert not [ln for ln in lines if ln.startswith(("ENV", "ARG")) and SECRET_ENV.search(ln)], "no secret baked into the image"


def test_root_dockerfile_is_multi_stage_and_read_only_friendly():
    lines = _dockerfile()
    assert len([ln for ln in lines if ln.startswith("FROM ")]) >= 3
    assert any("COPY --from=web" in ln for ln in lines) and any("COPY --from=deps" in ln for ln in lines)
    env = " ".join(ln for ln in lines if ln.startswith("ENV "))
    for want in ("PYTHONDONTWRITEBYTECODE=1", "DATABASE_URL=sqlite:////srv/var/", "STORAGE_DIR=/srv/var/", "OUTBOX_DIR=/srv/var/"):
        assert want in env
    # Railway rejects a Dockerfile VOLUME; /srv/var is mounted by the host (compose, Render disk, Railway volume)
    assert not any(ln.startswith("VOLUME") for ln in lines)
    assert any("compileall" in ln for ln in lines)


def test_dockerfile_copy_sources_exist_and_are_not_ignored():
    ignored = {ln.strip() for ln in (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
    for ln in _dockerfile():
        if ln.startswith("COPY ") and "--from=" not in ln:
            for src in ln.split()[1:-1]:
                assert (REPO / src).exists(), src
                assert src not in ignored and src != ".env", src


def test_start_script_migrates_then_execs_uvicorn_gracefully():
    script = (REPO / "deploy" / "start.sh").read_text(encoding="utf-8")
    assert "\r\n" not in script, "LF line endings only (the container runs /bin/sh)"
    assert script.index("alembic upgrade head") < script.index("exec python3 -m uvicorn")
    assert "--timeout-graceful-shutdown" in script and "set -eu" in script


def test_start_script_location_database_download_is_opt_in_and_never_fatal():
    script = (REPO / "deploy" / "start.sh").read_text(encoding="utf-8")
    assert '"${GEOIP_AUTO_UPDATE:-false}" = "true"' in script            # off unless the operator asks (CI never downloads)
    assert 'GEOIP_DB_PATH="${GEOIP_DB_PATH:-$STATE_DIR/geoip/city.mmdb}"' in script  # lands in the writable volume
    dl = script.index("python3 /srv/scripts/geoip_update.py")
    assert script.index('exec setpriv --reuid="$APP_USER"') < dl < script.index("exec python3 -m uvicorn")  # as app user
    assert 'timeout "${GEOIP_DOWNLOAD_TIMEOUT:-120}"' in script
    after = script[dl:].splitlines()
    assert after[1].strip().startswith("|| echo"), "a failed download must not stop the server"
    assert any("scripts/geoip_update.py" in ln for ln in _dockerfile() if ln.startswith("COPY"))


def test_compose_core_is_api_plus_pgvector_with_volumes():
    doc = _yaml("docker-compose.yml")
    services = doc["services"]
    core = {n for n, s in services.items() if not s.get("profiles")}
    assert core == {"postgres", "api"}
    assert services["postgres"]["image"].startswith("pgvector/pgvector:")
    assert services["api"]["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert "/readyz" in " ".join(services["api"]["healthcheck"]["test"])
    assert services["api"]["read_only"] is True and services["api"]["tmpfs"]
    assert "worker" in services["worker"]["profiles"]
    used = {v.split(":")[0] for s in services.values() for v in s.get("volumes", []) if not v.startswith(".")}
    assert used <= set(doc["volumes"])


def test_compose_app_services_override_the_entrypoint():
    services = _yaml("docker-compose.yml")["services"]
    for name in ("worker", "beat", "mcp"):
        assert services[name]["entrypoint"][0] == "python3", name
        assert "command" not in services[name], name


def test_compose_publishes_backing_services_on_localhost_only():
    services = _yaml("docker-compose.yml")["services"]
    for name, svc in services.items():
        if name == "api":
            continue
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port} on every interface"


def test_hosting_configs_point_at_real_health_routes():
    render = _yaml("render.yaml")["services"][0]
    railway = json.loads((REPO / "railway.json").read_text(encoding="utf-8"))
    assert _serves(render["healthCheckPath"])
    assert _serves(railway["deploy"]["healthcheckPath"])
    assert "startCommand" not in railway["deploy"], "the image ENTRYPOINT (migrate + graceful uvicorn) must run"
    assert render["disk"]["mountPath"] == "/srv/var"
    env = {e["key"]: e for e in render["envVars"]}
    assert env["DATABASE_URL"]["value"].startswith("sqlite:////srv/var/")
    assert all(env[k].get("sync") is False for k in ("SESSION_SECRET", "ADMIN_URL_TOKEN"))


def test_github_ci_covers_every_gate_without_secrets():
    doc = _yaml(".github/workflows/ci.yml")
    assert doc["env"]["LLM_MODE"] == "off"
    assert doc["permissions"] == {"contents": "read"}
    jobs = doc["jobs"]
    assert {"backend-lint", "test-sqlite", "test-postgres", "eval", "web", "e2e", "docker"} <= set(jobs)
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for needle in ("ruff check", "mypy app", "pg_test.py", "eval_blind.py", "eval_all.py", "npm run build", "playwright",
                   "docker build", "smoke_deploy.py"):
        assert needle in text, needle
    assert "secrets." not in text
