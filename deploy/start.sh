#!/bin/sh
# Container entrypoint (W9). Configuration comes from the environment only.
#   1. make sure the writable state folders exist (the image itself can run with a read-only root filesystem);
#   2. `alembic upgrade head` unless MIGRATE_ON_START=false. Several replicas starting together are safe: on PostgreSQL the
#      migration runner holds an advisory lock (backend/migrations/env.py), so the others wait and then find nothing to do;
#   3. exec uvicorn so it is PID 1's direct child target: SIGTERM from `docker stop` / the platform triggers a graceful
#      shutdown (in-flight requests get GRACEFUL_TIMEOUT seconds, the scheduler stops, pooled DB connections close).
set -eu

STATE_DIR="${STATE_DIR:-/srv/var}"
APP_USER=app

# Started as root (the image default): platform volumes such as Railway's are mounted root-owned, so hand the state
# folder to the app user, then drop to it for good. Nothing else runs as root; the app itself never does.
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$STATE_DIR"
  if [ "$(stat -c %u "$STATE_DIR")" != "$(id -u "$APP_USER")" ]; then
    echo "start.sh: giving $STATE_DIR to $APP_USER (it was owned by uid $(stat -c %u "$STATE_DIR"))"
    chown -R "$APP_USER:$APP_USER" "$STATE_DIR"
  fi
  exec setpriv --reuid="$APP_USER" --regid="$APP_USER" --init-groups --no-new-privs "$0" "$@"
fi

if ! mkdir -p "$STATE_DIR" "${STORAGE_DIR:-$STATE_DIR/storage}" "${OUTBOX_DIR:-$STATE_DIR/outbox}"; then
  echo "start.sh: $STATE_DIR is not writable by uid $(id -u). Start the container as root (the image default) so it can" \
       "take ownership, or mount the folder writable for this user." >&2
  exit 1
fi

# Optional city/country lookup for the admin console (GEOIP_AUTO_UPDATE=true). The free database is too big for the
# image, so it is fetched into the state volume on first start and refreshed when older than 30 days. A failed or slow
# download never stops the server: locations just show "unknown" until the next start.
if [ "${GEOIP_AUTO_UPDATE:-false}" = "true" ]; then
  export GEOIP_DB_PATH="${GEOIP_DB_PATH:-$STATE_DIR/geoip/city.mmdb}"
  if [ ! -s "$GEOIP_DB_PATH" ] || [ -n "$(find "$GEOIP_DB_PATH" -mtime +30 2>/dev/null)" ]; then
    echo "start.sh: downloading the location database to $GEOIP_DB_PATH"
    timeout "${GEOIP_DOWNLOAD_TIMEOUT:-120}" python3 /srv/scripts/geoip_update.py \
      || echo "start.sh: location database download failed; continuing without city/country lookup" >&2
  fi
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
