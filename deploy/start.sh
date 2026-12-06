#!/bin/sh
# Container entrypoint (W9). Configuration comes from the environment only.
#   1. make sure the writable state folders exist (the image itself can run with a read-only root filesystem);
#   2. `alembic upgrade head` unless MIGRATE_ON_START=false. Several replicas starting together are safe: on PostgreSQL the
#      migration runner holds an advisory lock (backend/migrations/env.py), so the others wait and then find nothing to do;
#   3. exec uvicorn so it is PID 1's direct child target: SIGTERM from `docker stop` / the platform triggers a graceful
#      shutdown (in-flight requests get GRACEFUL_TIMEOUT seconds, the scheduler stops, pooled DB connections close).
set -eu

STATE_DIR="${STATE_DIR:-/srv/var}"
if ! mkdir -p "$STATE_DIR" "${STORAGE_DIR:-$STATE_DIR/storage}" "${OUTBOX_DIR:-$STATE_DIR/outbox}"; then
  # Usual cause: a platform volume mounted root-owned while this image runs as the non-root "app" user.
  echo "start.sh: $STATE_DIR is not writable by uid $(id -u). Mount it writable for this user" \
       "(Railway: set the service variable RAILWAY_RUN_UID=0; Docker: a named volume or a chown'd bind mount)." >&2
  exit 1
fi

if [ "${MIGRATE_ON_START:-true}" = "true" ]; then
  # alembic itself logs nothing here (env.py does not load alembic.ini logging), so mark start and end for the operator.
  migrate_started=$(date +%s)
  echo "start.sh: alembic upgrade head (PostgreSQL: waits for the migration advisory lock)"
  python3 -m alembic upgrade head
  echo "start.sh: migrations at head after $(( $(date +%s) - migrate_started ))s"
fi

exec python3 -m uvicorn app.main:app \
  --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-1}" \
  --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --timeout-graceful-shutdown "${GRACEFUL_TIMEOUT:-25}" \
  --no-server-header
