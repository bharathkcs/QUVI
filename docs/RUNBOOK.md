# QUVI: operations runbook

For whoever deploys and runs the app. Nothing here has been deployed: the owner approves any deploy (master plan, section 0).
Every command runs from the repository root unless it says `backend/`.

## 1. What runs

| Piece | What it is | Needed |
|---|---|---|
| `api` | FastAPI app (`backend/app`). It serves the API **and** the built web UI (`web/out`) on one origin, port 8000. | always |
| PostgreSQL 16 + pgvector | system of record (`pgvector/pgvector:pg16`). SQLite works for a single-node demo. | production |
| `/srv/var` volume | the only writable path in the image: SQLite file (if used), uploaded documents, outbox, page-image cache, admin URL file. | always |
| `worker` + `beat` + Redis | Celery background runs and schedules (compose profile `worker`). Without them the in-process scheduler runs. | optional |
| MinIO / S3 | object storage for documents (`STORAGE_BACKEND=minio` or `s3`, `S3_BUCKET`). | optional |

The image (root `Dockerfile`) is multi-stage (web build, Python deps, slim runtime), runs as uid 10001, has no secrets baked in,
precompiles bytecode and works with `--read-only` plus a `/tmp` tmpfs. Its entrypoint `deploy/start.sh`:
creates the state folders, runs `alembic upgrade head` (unless `MIGRATE_ON_START=false`), then `exec`s uvicorn with a
graceful-shutdown window.

## 2. Deploy

Local, one command (API + PostgreSQL, migrations on start, UI at http://localhost:8000):

```sh
cp .env.example .env            # then set SESSION_SECRET etc. (section 3)
docker compose up -d --build
docker compose ps               # api becomes "healthy" when /readyz passes
python scripts/smoke_deploy.py --base-url http://localhost:8000 --report reports/docker.md
```

Add-ons: `docker compose --profile worker up -d` (Celery + Redis; then set `SCHEDULER=off`), `--profile s3` (MinIO),
`--profile mcp` (MCP server, set `MCP_AUTH_TOKEN`), `--profile offline` (Ollama), `--profile observability` (Langfuse).

Hosted (configs are validated by `backend/tests/test_ops_deploy_config.py`; none has been applied):

* **Render**: `render.yaml` (Docker runtime, disk at `/srv/var`, health check `/readyz`, `autoDeploy: false`). Fill the `sync: false` values in the dashboard.
* **Railway**: `railway.json` (Dockerfile builder, health check `/readyz`; the image entrypoint runs migrations). Add a PostgreSQL plugin and set `DATABASE_URL=postgresql+psycopg://...`.
* **Any container host**: `docker run -p 8000:8000 --read-only --tmpfs /tmp -v pdesk-var:/srv/var --env-file prod.env quvi`.

Release order: build image -> back up (section 6) -> deploy new image (it migrates on start) -> wait for `/readyz` -> run `scripts/smoke_deploy.py` -> keep the previous image tag for rollback (section 5).

## 3. Configuration (environment only)

All configuration is environment variables (`.env.example` lists every one, `[required]` marks the must-haves).
With `APP_ENV=production` the app **refuses to start** when an unsafe default is present (`backend/app/config.py`, `startup_problems`).

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `dev` | `production` turns on the start-up checks and requires migrations at head for `/readyz`. |
| `DATABASE_URL` | SQLite file | `postgresql+psycopg://user:pass@host:5432/db` in production. |
| `DB_POOL_SIZE` | 10 | PostgreSQL pool per process (+40 overflow, pre-ping, 30-min recycle; size + overflow must stay above the 40 request threads). Keep `processes x 50` under the server's `max_connections`. |
| `SESSION_SECRET` | placeholder | **required**, >= 32 random chars. Signs login cookies. |
| `AUTH_REQUIRED` | `true` | `false` only for tests/local dev (refused in production). |
| `CORS_ORIGINS` | `http://localhost:3000` | the real site origin(s); `*` is refused in production. |
| `ADMIN_URL_TOKEN` | unset | secret admin console path; when unset in dev a token is generated into `/srv/var/admin_url.txt`. |
| `LLM_MODE` | `replay` in the image | `off` = rules only, `replay` = recorded demo run (never calls out), `cloud`/`local`/`hybrid` need keys/models. |
| `STORAGE_BACKEND`, `S3_*` | `local` | object storage; `S3_BUCKET` required for `s3`/`minio`. |
| `STATE_DIR` | `/srv/var` | writable root used by `deploy/start.sh`. |
| `MIGRATE_ON_START` | `true` | set `false` when a separate release job runs `alembic upgrade head`. |
| `WEB_CONCURRENCY` | 1 | uvicorn worker processes. With SQLite keep 1. |
| `GRACEFUL_TIMEOUT` | 25 | seconds in-flight requests get after SIGTERM. Keep the platform's stop timeout above it (compose: 30 s). |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxies trusted for `X-Forwarded-*` (set to the load balancer's address range). |
| `METRICS_ENABLED` / `METRICS_TOKEN` | `false` / unset | Prometheus `/metrics`; when the port is reachable from outside, set the token. |
| `SENTRY_DSN` | unset | Sentry-compatible error tracking (needs `sentry-sdk` added to the image); no PII is sent. |
| `READY_REQUIRE_MIGRATIONS` | on in production | `/readyz` fails unless the schema is at the Alembic head. |
| `ANALYTICS_RETENTION_DAYS` | 180 | usage analytics older than this are purged by the daily job. |
| `BACKUP_DIR`, `BACKUP_RETENTION_DAYS`, `BACKUP_KEEP_MIN` | `backups`, 30, 7 | backup location and retention (section 6). |

### Secrets

Never commit `.env` or put secrets in `docker-compose.yml`, `render.yaml` or the image. Use the host's secret store
(Render/Railway dashboard, Docker/Kubernetes secrets). Secrets: `SESSION_SECRET`, `ADMIN_URL_TOKEN`, `ADMIN_VIEW_TOKEN`,
`TOKEN_ENCRYPTION_KEY`, `MCP_AUTH_TOKEN`, `METRICS_TOKEN`, `SENTRY_DSN`, database password, provider API keys, SMTP/Twilio credentials.

### Rotate `SESSION_SECRET`

1. Generate: `python -c "import secrets;print(secrets.token_urlsafe(48))"`.
2. Set it in the secret store and redeploy (rolling restart is fine).
3. Effect: every login cookie signed with the old secret is rejected, so every user signs in again (email + password/PIN; nothing else is lost).
   To end the sessions of one user only, use the admin console "sign out" (it bumps that user's session epoch) instead.

Rotate `ADMIN_URL_TOKEN` from the admin console ("rotate URL"; all admin sessions end) or by changing the variable and restarting.

## 4. Health, metrics, logs

| Endpoint | Use | Behaviour |
|---|---|---|
| `GET /healthz` | liveness (Docker `HEALTHCHECK`, k8s livenessProbe) | 200 `{"status":"ok"}`; touches nothing else, so a slow database never restarts a healthy container. |
| `GET /readyz` | readiness / deploy gate (compose, Render, Railway) | 200 when the database answers, the schema is at the Alembic head (or unversioned when not required) and storage is writable (probe file written and deleted); otherwise 503 with each check's detail. |
| `GET /metrics` | Prometheus scrape (internal) | 404 unless `METRICS_ENABLED=true`; with `METRICS_TOKEN` needs `Authorization: Bearer <token>`. |
| `GET /api/v1/healthz`, `/api/v1/readyz` | older clients | unchanged. |

Metric series (text format 0.0.4, standard library only):
`pdesk_http_requests_total{method,route,status}`, `pdesk_http_request_duration_seconds{method,route}` (histogram; `route` is the
route template, never a raw id), `pdesk_agent_runs_total{agent,status}`, `pdesk_agent_run_duration_seconds_sum/_count{agent}`,
`pdesk_llm_calls_total{model,ok}`, `pdesk_llm_cost_usd_total{model}`, `pdesk_outbox_depth{table}`, `pdesk_metrics_db_scrape_ok`.
HTTP series are per process; agent/LLM/outbox series are read from the database at scrape time, so they agree across processes.

Suggested alerts: `/readyz` failing for 2 minutes; 5xx ratio > 2 % over 10 minutes; p95 of `pdesk_http_request_duration_seconds`
> 1 s for read routes; `increase(pdesk_agent_runs_total{status="failed"}[1h]) > 0`; `pdesk_outbox_depth > 100` for 15 minutes;
`increase(pdesk_llm_cost_usd_total[1d])` above the monthly budget / 30; `pdesk_metrics_db_scrape_ok == 0`.

Logs are one JSON object per line on stdout (`request_id`, `run_id`, `path`, `status`, `ms`), with secrets and admin tokens
redacted. Send stdout to the platform's log store. Every response carries `X-Request-ID`; quote it in incident notes.

## 5. Database migrations

* Additive only (master plan rule 9). `passport_events`, `llm_calls`, `config_history` are append-only.
* Applied automatically on start (`deploy/start.sh`). Replicas starting together are safe: on PostgreSQL the runner takes
  `pg_advisory_lock` (`backend/app/db.py: migration_lock`), the others wait and then find nothing to do.
* Manual: `cd backend && DATABASE_URL=... python -m alembic upgrade head` (`current`, `history` to inspect).
* Rollback of code: deploy the previous image tag. The schema only ever gains columns/tables, so the previous version runs on it.
* Rollback of a migration (only if a migration itself is wrong): back up first, then `python -m alembic downgrade -1`.
  `backend/tests/test_migrations.py` and `test_ops_health.py` prove upgrade -> check -> downgrade base -> upgrade on SQLite
  and (via `scripts/pg_test.py`) on PostgreSQL 16 + pgvector.

## 6. Backup and restore

```sh
# back up database + document storage into one archive with SHA-256 manifest, then apply retention
DATABASE_URL=... STORAGE_DIR=/srv/var/storage python scripts/backup.py --out /backups
# restore (stop the app first); existing data is kept aside, never deleted
DATABASE_URL=... STORAGE_DIR=/srv/var/storage python scripts/restore.py /backups/pdesk-backup-<stamp>.tar.gz --force
cd backend && python -m alembic upgrade head      # then start the app and run scripts/smoke_deploy.py
```

* SQLite: online consistent copy through the sqlite3 backup API (safe while the app runs). PostgreSQL: `pg_dump --format=custom`
  (password passed through `PGPASSWORD`, never on the command line); restore uses `pg_restore --clean --if-exists --single-transaction`
  after dumping the current database to `pre-restore-<stamp>.dump`.
* Restore verifies every file's checksum and refuses unsafe archive paths before touching anything.
* Object storage (S3/MinIO): enable bucket versioning and lifecycle rules at the provider; the script backs up local storage only.
* Schedule: daily `scripts/backup.py` (cron, a platform job, or inside the container: `docker compose exec api python /srv/scripts/backup.py --out /srv/var/backups`),
  copy archives off the host, keep `BACKUP_RETENTION_DAYS` (default 30) with at least `BACKUP_KEEP_MIN` (default 7).
  Test a restore into a scratch database every quarter. Tested by `backend/tests/test_ops_backup.py` (SQLite always; PostgreSQL in `pg_test.py` runs).

Data retention: usage analytics `ANALYTICS_RETENTION_DAYS` (default 180, daily purge); backups as above. Project data,
decisions and the audit chain are kept until a user or admin deletes them (deletions are audited).

## 7. Incident steps

1. **Is it up?** `curl -fsS https://<host>/healthz` then `/readyz`. The 503 body names the failing check.
2. **Database check failing**: confirm the database is reachable and not out of connections (`select count(*) from pg_stat_activity`);
   lower `DB_POOL_SIZE` or `WEB_CONCURRENCY`, or raise `max_connections`.
3. **Migrations check failing** (`behind`/`unknown`): a deploy started without migrating. Run `alembic upgrade head`; `unknown`
   means the database is ahead of this code (an image rollback past a migration): deploy the newer image.
4. **Storage check failing**: the `/srv/var` volume is full or mounted read-only; free space or fix the mount.
5. **Errors spike**: search logs by `X-Request-ID`; check `pdesk_agent_runs_total{status="failed"}`; switch an agent off from
   the admin console (it stops new runs without deleting anything) or turn on maintenance mode (writes return 503, reads continue).
6. **Suspected secret leak**: rotate the secret (section 3), check the admin audit log, then review access logs.
7. **Data loss**: stop writes (maintenance mode), restore the latest good backup (section 6) into a scratch database first, compare, then restore for real.
8. Afterwards: write a short note (time line, cause, fix, the request ids) and add a regression test.

## 8. Testing the deployment locally

* Whole backend suite on SQLite: `cd backend && .venv/Scripts/python -m pytest -q -p no:cacheprovider` (`-n 4` with pytest-xdist).
* Whole backend suite on PostgreSQL 16 + pgvector without Docker: `pip install pgserver` (dev only) then `python scripts/pg_test.py`
  (`--workers 4` for xdist; `--url` to use an existing server, which is what CI does).
* CI definitions: `.github/workflows/ci.yml` (ruff, mypy, pytest SQLite + PostgreSQL, eval_blind, eval_all, web lint/types/build,
  Playwright, docker build, container smoke test) and `.gitlab-ci.yml` (same gates). Neither has been pushed or run on a hosted runner.

## 9. Supply chain

Python dependencies are pinned in `backend/requirements.lock` (`==`). Hash-pinned installs (`pip install --require-hashes`) need a
lock generated with hashes for the Linux target (`pip-compile --generate-hashes` in a Linux container); this has not been done
because Docker is not available on the build machine. JavaScript: `web/package-lock.json` with `npm ci`; `npm audit --omit=dev` runs in CI.

## 10. TRACK03 go-live (2026-12-07)

Use the Railway steps in section 2 (Deploy). Before going live, also do these:

1. **Database.**
   - Use PostgreSQL. Set `DATABASE_URL` to the Railway Postgres URL, as `postgresql+psycopg://...`.
   - `deploy/start.sh` runs `alembic upgrade head` on start, unless `MIGRATE_ON_START=false`.
   - Three new migrations, all additive: `c4d5e0de0014` (jobs), `d6e7f0de0015` (email inbox columns) and `e8f9f0de0016`
     (item ETA columns).
2. **Background jobs.**
   - With one web process, `JOBS_RUNNER=thread` is enough (`JOBS_POOL_SIZE` threads, default 2).
   - With several processes or replicas, set `CELERY_BROKER_URL` (Redis) and run the `worker` service, which handles
     `app.conductor.tasks.run_job`. `JOBS_RUNNER` then defaults to `celery`.
   - Jobs left `queued` or `running` by a restart are picked up again at start (`jobs.recover()`).
3. **Backups.** Schedule `python scripts/backup.py` daily, and test a restore once with `scripts/restore.py` (section 6).
4. **Rate limits.**
   - Uploads are limited to `RATE_LIMIT_UPLOAD_PER_MIN` (30). This now includes bulk supplier-name suggestions.
   - Stateless agent calls are limited to `RATE_LIMIT_AGENTS_PER_MIN` (20).
   - Keep `RATE_LIMITS` on. With more than one replica, set `REDIS_URL` so replicas share the counts.
5. **Admins.** Set `ADMIN_SELF_CLAIM=false` once the admins in `ADMIN_EMAILS` have signed up.
6. **GeoIP.** Set `GEOIP_AUTO_UPDATE=true` on Docker / Railway, so the free DB-IP Lite database is fetched on start.
7. **Outbound switches.**
   - These stay `off` until the owner approves each outside service: `AGENT_URL_FETCH`, `VENDOR_DISCOVERY`
     (+ `OPENCORPORATES_API_TOKEN`, optional `OPENCORPORATES_JURISDICTION`), `ALTERNATIVES_WEB_SEARCH` (+ `CATALOGUE_URLS` / `BRAVE_SEARCH_API_KEY`),
     `CARRIER_TRACKING` and `REGISTRY_MODE=live`.
   - `REAL_PUBLIC_DIR` is only for the evaluation script, never production.
8. **Secrets.**
   - Rotate the OpenAI key and the Gmail app password. Both were shared in chat.
   - Put the new values only in the platform's secret settings.

