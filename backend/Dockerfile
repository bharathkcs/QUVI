# Offline / pre-built variant of the root Dockerfile (W9). Use the ROOT Dockerfile for normal builds.
# This one does not build the web UI: run `make web-build` first (web/out must exist), and it can start from a locally
# imported base image on machines without registry access:
#   docker build -f backend/Dockerfile --build-arg BASE_IMAGE=pdesk-base:local --build-arg SKIP_INSTALL=1 .
# WITH_EMBEDDINGS=1 adds sentence-transformers + torch for local bge-m3 / bge-reranker-v2-m3 (about 2 GB more).
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
ARG SKIP_INSTALL=0
ARG WITH_EMBEDDINGS=0
WORKDIR /srv
RUN mkdir -p /tmp /srv/var && chmod 1777 /tmp
COPY backend/requirements.lock backend/requirements-embeddings.lock backend/
RUN if [ "$SKIP_INSTALL" != "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/* && \
      pip install --no-cache-dir -r backend/requirements.lock && \
      if [ "$WITH_EMBEDDINGS" = "1" ]; then pip install --no-cache-dir -r backend/requirements-embeddings.lock ; fi ; fi \
    && (id app >/dev/null 2>&1 || useradd --uid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin app)
COPY backend backend
COPY config config
COPY datasets datasets
COPY sample_docs sample_docs
COPY web/out web/out
COPY web/public/proof.json web/public/proof.json
COPY models models
COPY data/mock_registry data/mock_registry
COPY data/demo_feed data/demo_feed
COPY deploy/start.sh /srv/deploy/start.sh
RUN python3 -m compileall -q /srv/backend/app /srv/backend/migrations \
    && ln -sf /srv/var/admin_url.txt /srv/data/admin_url.txt && chmod 0555 /srv/deploy/start.sh && chown -R 10001 /srv/var
ENV PYTHONPATH=/srv/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp STATE_DIR=/srv/var \
    DATABASE_URL=sqlite:////srv/var/pdesk.db STORAGE_DIR=/srv/var/storage OUTBOX_DIR=/srv/var/outbox S3_CACHE_DIR=/srv/var/s3cache
VOLUME ["/srv/var"]
USER 10001
WORKDIR /srv/backend
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8000'), timeout=4)" || exit 1
ENTRYPOINT ["/srv/deploy/start.sh"]
