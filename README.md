# QUVI

**What it does, in three lines.** It answers the procurement question a project manager actually asks: *can this package be awarded today, to whom, and what is the proof?*
Eight agents collect and screen bids, check vendors, level bids line by line (gap pricing, tax, currency, quantity), check submittals clause by clause, forecast lead times and delivery risk on the project network, and watch shipping routes.
Every number on screen links to the line of the PDF it came from, or is marked `computed` with its inputs; the award is always a person's decision.

**Run it in one command:** `make demo` (or `docker compose up`), then open http://localhost:8000 and click **Try the demo project**. No AI key is needed: `LLM_MODE=off` is the default, and a recorded run (`LLM_MODE=replay`, `data/replays/demo/`) shows the "with AI" view without calling any provider.

**Proof:** the `/proof` page (and `docs/eval/REPORT.md`) shows sealed blind-set scores next to the first-run scores, the corrupted-claims and compromised-model results, and where the baseline still wins. The **Tour** button in the top bar walks a first-time user through six steps.

**Status:** built and tested. The AI layer is switched on with `LLM_MODE=cloud` and a provider key (see `.env.example`); with `LLM_MODE=off` every agent still works on checked rules.

**Login (owner's choice, deliberately light).** Email plus a password or 4-digit PIN of 4+ characters; a new email registers on first use (`AUTH_MIN_PASSWORD_LENGTH` raises the minimum, see ADR 0008). Known risk: anyone can pre-register an email they do not own; there is no email verification. Wrong tries lock the account for 15 minutes after 5 attempts, passwords are scrypt-hashed, sessions are signed HttpOnly cookies with CSRF protection, and roles are owner / approver / viewer.

## Quick start (one command)

Needs **Python 3.12+** and **Node.js 20+**. From the project folder run:

```
python run.py
```

It creates `backend/.venv`, installs `requirements.txt`, installs and builds the web app, creates a local `.env`
(SQLite database, local files, AI off: no keys or Docker needed) if you have none, prepares the database, starts the app and opens
**http://127.0.0.1:8000** in your browser. Run it again any time; finished steps are skipped.
Press Ctrl+C to stop. Use another port with `PORT=8080 python run.py`.

## Architecture

```mermaid
flowchart LR
  UI[Next.js static UI] -->|REST + CSRF| API[FastAPI]
  MCP[MCP server] --> API
  API --> WF[Conductor: outbox + LangGraph]
  WF --> AG[Agents A1-A8 + Ask]
  AG --> RU[Rules, units, Monte Carlo]
  AG --> TR[Trust guards: citation, number, injection]
  AG --> ML[ML models, gated]
  API --> DB[(SQLite / PostgreSQL + pgvector)]
  AG -.optional, off by default.-> LLM[LLM router]
```

| Agent | Job |
|---|---|
| A1 Intake | files, emails, XLSX/PDF bids, portal submissions, OCR flags |
| A2 Vendor trust | identity, certificates, debarment, bank/domain checks |
| A3 Bid leveling | line-by-line leveling, gap pricing, tax, currency, tie policy (ADR 0007) |
| A4 Submittal | clause-by-clause check, qualifier-aware parameter match |
| A5 Lead time | quantile model + conformal range, vendor delivery history |
| A6 Global watch | route / news / weather events with source health |
| A7 Delivery risk | Monte Carlo on the project network, latest safe PO date |
| A8 Alternatives | datasheet alternatives checked against the spec |
| Ask | cited answers from verified lines and structured records only |

## What the demo shows

1. **Bids close.** Three sealed bids open. A2 checks the vendors: A and C are Verified, while B is Unverified and comes with next steps. A3 levels the bids. B looks cheapest at 3.90 Cr, but it costs 4.20 Cr once freight (18 lakh) and testing (12 lakh) are added. Every number clicks through to the highlighted PDF line. The "note to AI reviewers" hidden in Vendor A's PDF is flagged and ignored. Vendor C is recommended at 4.00 Cr, and the award waits for you.
2. **Submittal.** A4 finds 12 kV and 45 °C deviating, and the type-test certificate is missing ("to follow"). 31.5 kA and 60 months comply, because the comparison is unit-aware. Verdict: revise and resubmit.
3. **Delivery.** A5 gives SWG-01 55–84 weeks (most likely 66). A7 runs 10,000 simulations and reports that the item **cannot** arrive by 15 Sep 2027. The what-if checkboxes show how much each action helps. A8 lists datasheet alternatives, each checked against the spec requirement by requirement.
4. **Global Watch.** Two independent sources report the Strait of Hormuz closed. That is severity 10, so it alerts for TX-02 by email, SMS and voice. A single-source attack report is capped at 7 and appears on the dashboard only.
5. **Ask why.** "Why not Vendor B?" is answered with verified citations. Questions with no answer in the documents are declined rather than made up.

## Measured results

| Check | Result |
|---|---|
| Backend tests (SQLite) | 2218 passed, 0 failed, 11 skipped; coverage 90% (agents/rules/trust 95%) |
| Static checks | ruff 0, `mypy --strict` 0, ESLint 0, tsc 0 |
| Browser | 32 Playwright journeys green; axe 0 serious/critical; Lighthouse a11y 100, desktop perf 95-100, mobile perf 72-85 |
| Blind set v1, first run -> now | A3 wrong winners 11 -> 0; A4 false APPROVED 4 -> 0; Ask grounded 0.455 -> 0.955 |
| Blind set v2 now | A3 wrong winners 0; A4 false APPROVED 0; A5 P50 MAE 7.71 vs 9.63 weeks (quote baseline); Ask grounded 0.983 |
| Unseen hold-out | not clean: A4 2 false APPROVED, A3 ties 6/10, A5 coverage 0.70 (see Limitations) |
| Load, 50 users, 1 SQLite worker | 0 errors; read p95 439 ms (target 300 ms not met) |
| Dependencies | pip-audit and npm audit: 0 known vulnerabilities |


## How it works

- **Rules decide; documents are evidence.** Verdicts, totals, labels and risk come from deterministic code: `rules/`, the pint unit engine and NumPy Monte Carlo. ML models rank vendors and forecast ranges, and only when they pass their gate.
- **No citation, no claim.** Every extracted value carries a quote that is re-checked against its page. Numbers in generated text are checked against the computed inputs. Ask why answers only from verified lines and decision records, and declines otherwise.
- **Prompt-injection defence.** The following text is flagged: text addressed to AI, white-on-white text, and text under 4 pt. It is excluded from extraction and retrieval and can never be cited.
- **People decide.** Awards, sending emails and accepting deviations are buttons, never chat.
- **Durable events.** Agent hand-offs go through a transactional outbox. A Celery worker (or the in-process runner) processes them idempotently, and a sweeper retries them. Failed jobs land in a dead-letter list with a Retry button.
- **One envelope everywhere.** REST, the UI and MCP all return the same result envelope.

## Layout

```
backend/app/
  agents/a1_intake … a8_alternatives   one package per agent
  rules/  trust/  parsing/ (PyMuPDF + Tesseract)  rag/  ml/  conductor/ (outbox, Celery, events)  notify/
  api/   mcp_server.py   runtime_config.py   storage.py (local / S3)
backend/tests/   backend/migrations/ (Alembic)
web/             Next.js 16 app (static export, served by FastAPI): app/ routes incl. admin and portal, components/, lib/, e2e/ (Playwright)
config/  datasets/ (+ holdout/)  models/  data/  docs/  reports/  loadtest/  deploy/
```

## Limitations (read before trusting this with real bids)

- **LLM off by default.** The LLM layer is built and tested with fakes and a replay provider, but no provider key was approved, so it was never run against a real model and the recorded demo prompts are out of date. Rules tuned on synthetic documents will miss wording they haven't seen. I wrote both re-worded hold-outs myself, so they share one writing style. Test with real bids before relying on the results.
- **Things that need keys or network access this build didn't have:** live vendor registries (GST/MCA/debarment), NewsAPI, live Gmail/Outlook/SMTP/Twilio sends, neural embeddings (bge-m3) and pgvector, and the GeoLite2 database. The clients, the OAuth flow and the fallbacks are written and tested with mocks. Without credentials, messages go to the outbox folder and vendors are checked against `data/mock_registry/`.
- **Calibration.** Model probabilities are calibrated with isotonic or sigmoid regression and gated on ECE. The item-matcher calibrator did not pass its gate, so it falls back as the spec allows. Agent-level confidence scores are still heuristic.
- **Ask why** misses 2 of 30 held-out questions. Tuning stopped there on purpose, to avoid overfitting.
- **Translations.** The Tamil and Hindi UI strings are my own and need review by a native speaker. Admins can override any string from the console.
- **Docker.** The image builds, passes the 20-check smoke test, runs non-root, and the suite passes on PostgreSQL with 6 known failures. The offline `backend/Dockerfile` variant was not built.
- **Scanned submittals.** No OCR engine is installed here; 6 scanned submittals per blind set are unscored.
- **Known misses on the unseen hold-out** (`docs/eval/HOLDOUT_V2.md`): A4 approved 2 submittals with a "standard or witness" clause; A3 tie packages reach READY_WITH_CONDITIONS 6/10; A5 P10-P90 coverage 0.70. The tuned blind numbers are not a clean blind result; the hold-out is.

## Security and deployment

`docs/RUNBOOK.md` has the deploy, backup, secrets and rotation steps. Dependencies: pip-audit and npm audit report 0 known vulnerabilities. Deploy configs (`render.yaml`, `railway.json`, `deploy/`) are validated locally, never pushed.

All companies, products, people and news in the data are fictional and marked "(synthetic)".
