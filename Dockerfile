# syntax=docker/dockerfile:1.7
# QUVI: one production image (W9). NOT deployed: the owner approves any deploy.
#   docker build -t quvi .
#   docker run --rm -p 8000:8000 --read-only --tmpfs /tmp -v pdesk-var:/srv/var -e SESSION_SECRET=... quvi
# Stages: web (Next.js static export) -> deps (Python virtualenv from the pinned lock) -> runtime (slim, non-root).
# FastAPI serves web/out at "/" so the UI and the API share one origin. Runtime state lives ONLY in /srv/var (volume):
# SQLite database (when DATABASE_URL is not PostgreSQL), uploaded documents, outbox, page-image cache, admin URL file.
# Everything else is read-only, so `--read-only` with a /tmp tmpfs works.

ARG PYTHON_IMAGE=python:3.12-slim
ARG NODE_IMAGE=node:22-slim

# ------------------------------------------------------------------ 1. web UI (static export)
FROM ${NODE_IMAGE} AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ------------------------------------------------------------------ 2. Python dependencies (exact pins from the lock)
FROM ${PYTHON_IMAGE} AS deps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY backend/requirements.lock /tmp/requirements.lock
# The lock pins the 47 direct and key transitive packages (==); pip resolves the rest. Hash pinning (--require-hashes)
# needs a fully hashed lock: see docs/RUNBOOK.md "Supply chain".
RUN /opt/venv/bin/pip install -r /tmp/requirements.lock

# ------------------------------------------------------------------ 3. runtime
FROM ${PYTHON_IMAGE} AS runtime
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="QUVI" org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.description="Construction procurement agents: bid leveling, submittals, lead time, delivery risk"
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home --home-dir /tmp --shell /usr/sbin/nologin app
WORKDIR /srv
COPY --from=deps /opt/venv /opt/venv
COPY backend backend
COPY config config
COPY datasets datasets
COPY sample_docs sample_docs
# The admin console and the EN/HI/TA strings ship inside the web export (web/out/admin, web/out/i18n), copied below.
COPY models models
# data/: read-only demo feed, mock registry and recorded replays (local runtime state is excluded by .dockerignore).
COPY data data
COPY deploy/start.sh /srv/deploy/start.sh
# Operator scripts inside the image: `docker compose exec api python /srv/scripts/backup.py --out /srv/var/backups`.
COPY scripts/backup.py scripts/restore.py scripts/smoke_deploy.py scripts/geoip_update.py /srv/scripts/
COPY --from=web /web/out web/out
# GET /api/v1/proof reads web/public/proof.json (routes_proof.PROOF); ship that one file, not the whole public folder.
COPY --from=web /web/public/proof.json web/public/proof.json
# Precompile bytecode so a read-only filesystem never needs __pycache__ writes; the admin URL file (written when
# ADMIN_URL_TOKEN is unset) is redirected into the state volume; /srv/var is the only writable application path.
RUN /opt/venv/bin/python -m compileall -q /srv/backend/app /srv/backend/migrations \
    && mkdir -p /srv/var && ln -sf /srv/var/admin_url.txt /srv/data/admin_url.txt \
    && chmod 0555 /srv/deploy/start.sh && chown -R app:app /srv/var

# Safe hosted defaults. LLM_MODE=replay answers from the recorded demo run, so no provider key is needed or called.
# Secrets (SESSION_SECRET, ADMIN_URL_TOKEN, provider keys, SENTRY_DSN, METRICS_TOKEN) are never baked in.
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/srv/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp \
    APP_VERSION=${APP_VERSION} LLM_MODE=replay DEMO_MODE=true SCHEDULER=off \
    STATE_DIR=/srv/var DATABASE_URL=sqlite:////srv/var/pdesk.db STORAGE_DIR=/srv/var/storage OUTBOX_DIR=/srv/var/outbox \
    S3_CACHE_DIR=/srv/var/s3cache PORT=8000 METRICS_ENABLED=false
# No VOLUME instruction: Railway rejects it. Mount persistent storage at /srv/var from the host instead
# (docker-compose "appstate" volume, Render disk, Railway volume, or `docker run -v ...:/srv/var`).
# No USER line: the entrypoint starts as root only to take ownership of the (possibly root-owned) /srv/var volume, then
# drops to the non-root "app" user with setpriv before migrations or the server run (deploy/start.sh).
WORKDIR /srv/backend
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8000'), timeout=4)" || exit 1
ENTRYPOINT ["/srv/deploy/start.sh"]