# QUVI — Quality · Unified · Vendor · Intelligence

**AI-assisted procurement for long-lead electrical equipment**

QUVI helps project teams buy critical, long-lead electrical equipment (switchgear, transformers, diesel generators
and similar packages) with confidence. It reads every vendor bid, specification and submittal, compares them on
true landed cost rather than quoted price, and checks each offer clause by clause against the specification. It
also forecasts delivery risk and supports each recommendation with evidence traced to the exact page of the source
document.

The result is a clear, defensible answer to the question every project manager faces before an award: **can this
package be awarded today, to whom, and on what evidence?** The final decision always rests with a person; QUVI
prepares the analysis and the proof.

### Key capabilities

- **True-cost bid leveling:** brings freight, testing, taxes, currency and unit differences into one comparable total.
- **Specification compliance:** checks each bid and submittal clause by clause and flags gaps and deviations.
- **Delivery-risk forecasting:** runs a 10,000-scenario simulation of vendor lead times against the project schedule.
- **Vendor trust and alternatives:** assesses supplier reliability and suggests qualified alternatives when a package is at risk.
- **Traceable evidence:** cites every figure to the source document line, and screens documents for hidden instructions aimed at AI.
- **Specialist agents:** Intake, Vendor trust, Bid leveling, Submittal check, Lead time, Global watch, Delivery risk, Alternatives and Ask, each also available over MCP.
- **Admin console:** controls features, models, colours and access centrally, with no code changes or redeployment.

| | |
|---|---|
| **Live app** | **https://quvi.disruptiqai.com/**  (no install needed: open it, create an account, click **Try the sample project**) |
| **Live demo video** | https://youtu.be/Og2nWZT_kX4  (product walkthrough) |
| **Pitch deck video** | https://youtu.be/dpyoL4RB7K8  (the problem, the solution and the results) |
| **Source code** | https://github.com/bharathkcs/QUVI |
| **Run it yourself** | one command, `python run.py` (see below) |
| **Datasets** | what is real, what is synthetic, and why: [Datasets and rationale](#datasets-and-rationale-track-03) · full card in [docs/DATASET_CARD.md](docs/DATASET_CARD.md) |
| **Pitch deck** | [docs/demo/QUVI_Hackathon_Deck.pptx](docs/demo/QUVI_Hackathon_Deck.pptx) |

**Proof:** the `/proof` page (and `docs/eval/REPORT.md`) shows sealed blind-set scores next to the first-run scores, the corrupted-claims and compromised-model results, and where the baseline still wins. The **Tour** button in the top bar walks a first-time user through six steps.

**Login (owner's choice, deliberately light).** Email plus a password or 4-digit PIN of 4+ characters; a new email registers on first use (`AUTH_MIN_PASSWORD_LENGTH` raises the minimum, see ADR 0008). Known risk: anyone can pre-register an email they do not own; there is no email verification. Wrong tries lock the account for 15 minutes after 5 attempts, passwords are scrypt-hashed, sessions are signed HttpOnly cookies with CSRF protection, and roles are owner / approver / viewer.

---

## Run QUVI on your own computer (about 10 minutes the first time)

### 1. Install two things (once)

| Needs | Version | Get it |
|---|---|---|
| Python | 3.12 or newer | https://www.python.org/downloads/ (Windows: tick **"Add python.exe to PATH"** in the installer) |
| Node.js | 20 or newer (LTS) | https://nodejs.org |

Check them in a terminal: `python --version` and `node --version`.
(On macOS / Linux the command may be `python3` instead of `python`.)

### 2. Open a terminal in the project folder

Unzip QUVI, then open a terminal **inside the unzipped `QUVI` folder**, the one that contains `run.py`,
`requirements.txt` and this `README.md`:

```
cd path/to/QUVI
```

(Windows: open the folder in File Explorer, click the address bar, type `cmd` and press Enter.)
Or get the code from GitHub: `git clone https://github.com/bharathkcs/QUVI.git` then `cd QUVI`.

### 3. Run one command

```
python run.py
```

That is all. It downloads and installs everything on its own:

1. creates a private Python environment in `backend/.venv`;
2. installs every Python package in `requirements.txt` (exact versions, tested);
3. installs the web packages (`npm ci`) and builds the web app;
4. creates a local `.env` settings file (SQLite database, local files, AI off: **no keys, no Docker, no database server**);
5. prepares the database, starts QUVI and opens **http://127.0.0.1:8000** in your browser.

The first run downloads a few hundred MB and takes 5-10 minutes. Later runs skip the finished steps and start in
seconds. Stop with **Ctrl+C**; start again with the same `python run.py`. Port 8000 busy? `PORT=8080 python run.py`
(Windows PowerShell: `$env:PORT=8080; python run.py`).

Manual alternative (same result):

```
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r requirements.txt        # macOS / Linux: backend/.venv/bin/python
cd web && npm ci && npm run build && cd ..
cd backend && .venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m uvicorn app.main:app --port 8000                # run from the backend/ folder
```

### 4. Use it

1. Open **http://127.0.0.1:8000** and click **Create account** (any email and a 4-digit PIN; nothing is emailed).
2. Click **Try the sample project**: a full MV switchgear package with three bids, a submittal and a schedule loads in
   seconds, already run through all nine agents.
3. Or create your own project and upload files from `sample_data/` (next section).
4. **Admin console** (optional): add your email to the `.env` file in the project folder,
   `ADMIN_EMAILS=you@example.com`, restart with `python run.py`, sign in, and open **http://127.0.0.1:8000/console**.
5. **AI answers** (optional): QUVI works fully without AI. To switch it on, put `LLM_MODE=cloud` and your key
   (`OPENAI_API_KEY=...` or `ANTHROPIC_API_KEY=...`) in `.env` and restart. Every option is explained in `.env.example`.

Docker instead of Python/Node: `docker compose up`, then open http://localhost:8000.

---

## Datasets and rationale (Track 03)

QUVI is a Track 03 entry: a suite of specialist procurement agents (Vertical Agents) that Amber can call. The challenge
rules ask for public sources or sample data we create ourselves, no confidential client data, and an explanation of how
every dataset was built. This section answers that. Every source is cited, and synthetic data is always labelled as
synthetic.

### Why we use two kinds of data

| Need | Data we use | Why |
|---|---|---|
| Prove the agents work on documents they have never seen | **Real public-record documents** (US city, county and state bid files) | Real vendors write quotes in messy, inconsistent ways: mixed delivery terms, conflicting validity dates, freight and tax buried in footnotes, garbled text layers. Only real documents show whether the agents can cope. |
| Measure accuracy with a known right answer | **Synthetic datasets with answer keys**, generated by our own scripts | Procurement data is confidential, so labelled real data at scale is not available to us. Synthetic sets let us plant known traps (hidden exclusions, unit errors, debarred vendors, prompt injection inside PDFs) and score every agent exactly. |
| Keep the scoring honest | **Sealed blind and hold-out sets**, built by a separate generator | Each set was sealed with a SHA-256 manifest before any agent ran on it, so no rule or model could be tuned to the answers. QUVI contains no built-in answers. |
| Show the product end to end | **Hand-authored sample projects** (US switchgear and an Indian project in INR) | They give judges a realistic package to upload and follow from bid to award. |

### Real data (public records)

| Folder or file | What it is | Source |
|---|---|---|
| `sample_data/real-public-bids/` | 16 real public-record documents: 8 vendor quotes (Caterpillar dealer, Cummins, Kohler, Generac, Eaton and transformer makers), bid tabulations, a 6-offer comparison, specifications and RFPs for generators, transformers and 15 kV switchgear | Published online by US public bodies. The source URL of each file is in `scripts/fetch_real_public.py`. |
| `eval/real_public/expected.yaml` | The correct reading of the 8 quotes (supplier, total, currency, validity, delivery, warranty, freight, tax), written by hand from each document | Our own reading. Documents are matched by SHA-256. Results are in [docs/eval/REAL_PUBLIC.md](docs/eval/REAL_PUBLIC.md). |
| `datasets/lead_times_public.csv` | 15 quoted lead times copied from 6 of the public documents, each with document, page, line and the printed words | Public documents (cited per row). Used to anchor Lead time ranges; see [docs/eval/LEAD_TIME_PUBLIC.md](docs/eval/LEAD_TIME_PUBLIC.md). |
| `datasets/lead_time/public_benchmarks.csv` | 8 published equipment lead-time figures | Public articles; each row has its `source_url`. |

We say plainly where these results are still optimistic: the 8 real quotes were also used while the reading rules were
being written, so they are a development set, not a held-out score.

### Synthetic data (made by us, labelled as such)

| Folder | What it is | How it was made |
|---|---|---|
| `datasets/` | Training and test data for the specialist models: lead-time history (1,500 rows), bid lines with planted price anomalies (2,803), vendors with risk flags (600), supply-chain events (420), item pairs for record linking (700), submittal requirement checks (360), commercial clauses (420) and 20 hand-written trap tests | `scripts/generate_datasets.py --seed 42` (reproducible). Every row is marked `is_synthetic=1` and has a train / validation / test split. Lead-time figures are anchored to the public benchmarks above. |
| `eval/blind*`, `eval/holdout*` | Sealed blind and hold-out sets (generation 2, for example: 100 bid packages, 60 submittals, 300 lead-time rows and 120 Ask questions, 30 of them prompt-injection cases). These large folders are in the GitHub repository and left out of the submission zip to meet its size limit. | A separate generator (`scripts/make_blind_v2.py`, `make_blind_v3.py`), sealed before first use. Includes mixed currencies and GST/VAT, Hindi and Tamil labels, XLSX bids, revised bids, duplicate vendors and scanned pages. |
| `sample_docs/` | The built-in sample project: an MV switchgear spec, 3 bids, 1 submittal, a schedule, a procurement log and an answer key | Written by us (`scripts/make_sample_docs.py`). |
| `sample_data/india-sample-bids/` | "Tower B, Chennai" in INR: a 500 kVA diesel generator and a 1000 kVA transformer, each with a spec, three bids, a submittal and a revised bid | Written by us. All companies are fictional and marked "(synthetic)"; GST numbers use a placeholder that matches no real business. |
| `data/mock_registry/`, `data/demo_feed/` | Vendor-registry answers and news articles for the offline demo | Written by us. Every entry is marked "(synthetic)"; the events are invented, so they are never shown as real news. |

**What we never do:** use confidential client data, present synthetic rows as real, or invent vendors, products, model
numbers or sources in an answer. When an agent cannot support a finding with a source, it lowers its confidence and
hands the decision to a person. Full details, label rules and baseline results: [docs/DATASET_CARD.md](docs/DATASET_CARD.md).

## Sample data: what to upload

| Folder | What it is | Use it for |
|---|---|---|
| `sample_docs/` | **The built-in sample project** (the one **Try the sample project** loads): MV switchgear spec `spec_26_13_00_MV_switchgear.pdf`, three bids `bid_vendor_A/B/C.pdf` (A hides an instruction aimed at the AI), submittal `submittal_vendor_C.pdf`, `schedule.csv`, `procurement_log.csv`, datasheets and XLSX bids. Synthetic. | The main demo. Upload them yourself to watch each agent work. |
| `sample_data/india-sample-bids/` | Two Indian packages for "Tower B, Chennai" in INR: a 500 kVA diesel generator (DG-01) and a 1000 kVA transformer (TX-01), each with a spec, three bids, a submittal and an optional revised bid. Synthetic companies. Step-by-step guide in its `README.txt`. | A fresh project end to end: hidden extras, ex-works prices, aluminium vs copper, failed losses. |
| `sample_data/real-public-bids/` | 16 **real public-record documents** found online (US city and state bid files): generator and transformer quotes, bid tabulations, specs and RFPs. | Showing QUVI on real-world PDFs it was never trained on. Upload in bulk. |
| `datasets/` | Synthetic training and evaluation data for the ML models and agents (vendor risk, lead time, price anomaly, clause and news classifiers, trap tests) plus `lead_times_public.csv` (15 lead times read from public bids). Described in `docs/DATASET_CARD.md`. | Retraining models, reading the evaluation. |
| `eval/` | Sealed blind test sets used for the scores on the `/proof` page. | Evaluation only: do not edit. |
| `data/replays/demo/` | A recorded AI run, so the "with AI" view can be shown without a key (`LLM_MODE=replay`). | Demo without an AI key. |

---

## Run the tests (optional)

From the `backend/` folder: `.venv/Scripts/python -m pip install pytest respx aiosmtpd "moto[server]" mmdb_writer netaddr hypothesis` (once), then
`.venv/Scripts/python -m pytest -q` (2749 passed on 8 Dec 2026). Browser tests, from `web/`: `npx playwright install chromium`
once, then `npm run build` and `npx playwright test`.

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
| Backend tests (SQLite) | 2749 passed, 0 failed, 8 skipped (8 Dec 2026) |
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
- **Real public quotes** ([docs/eval/REAL_PUBLIC.md](docs/eval/REAL_PUBLIC.md)): Bid leveling rules read 104 of 104 hand-checked values right on 8 real US generator / transformer quotes (57/104 before the fixes). The same 8 quotes were used to write the fixes, so this is a development-set score, not a held-out one: expect misses on new documents. The Submittal check reads the real numbered fill-in spec (123 requirements). On the 300 kW spec vs 40 kW quote it finds the rating short, held for an engineer's review. The LLM column is not run.
- **Known misses on the unseen hold-out** (`docs/eval/HOLDOUT_V2.md`): A4 approved 2 submittals with a "standard or witness" clause; A3 tie packages reach READY_WITH_CONDITIONS 6/10; A5 P10-P90 coverage 0.70. The tuned blind numbers are not a clean blind result; the hold-out is.

## MCP tools and agent API

### Use any specialist on its own (no project, no setup)

Pass documents by value as `{name, base64}`. The tools never touch a project and store nothing. Each one has an MCP tool
and a REST twin (signed-in user, `POST /api/v1/agents/...`, 20 calls/min). Input and output JSON Schemas are in
[docs/schemas/](docs/schemas/) and at `GET /api/v1/schemas`. They share these types: `Document`, `Source`, `Envelope`,
`Bid`, `ScopeLine` and `Vendor`, so one tool's output can feed the next. Every envelope carries `model`, `cost_usd` and
`latency_ms`. A `{name, url}` document is fetched only when `AGENT_URL_FETCH=on` (off by default; https and public hosts
only).

| MCP tool | REST twin | Model (LLM off) | Cost | Time per call* |
|---|---|---|---|---|
| `level_bids_from_documents(documents, spec?, currency, category)` | `/agents/level-bids` | rules | $0 | 43 ms (2 bids + spec) |
| `check_submittal_from_documents(spec, datasheet, category)` | `/agents/check-submittal` | rules | $0 | 705 ms |
| `predict_lead_time_for(category, rating, region, quantity, vendor_quote_weeks)` | `/agents/predict-lead-time` | lead_time@3.0.0 (local model) | $0 | 20 ms |
| `assess_vendor_by_name(name, country, registry_ids)` | `/agents/assess-vendor` | vendor_risk_rank@1.0.0 (local), offline registry | $0 | 10 ms |
| `extract_bid(document)` | `/agents/extract-bid` | rules | $0 | 23 ms |

\*Median of 3 warm calls on the synthetic sample documents, on one laptop, measured 2026-12-07 with `LLM_MODE=off`.
Parsing time grows with the document. The two real transformer quotes (files 06 and 07) took 15 s in one call, because
two pages of file 07 are scans read by OCR. Cost and time with a cloud model are not measured yet: the owner has not
approved a provider key.

Those two real quotes, levelled with one call, return a schema-valid envelope with "no comparison possible" and the
reasons: neither quote prices testing, factory tests or oil fill, and there is no peer price to fill the gap. QUVI asks
for clarification instead of guessing.

### Project tools


```
python -m app.mcp_server           # stdio, for local clients
python -m app.mcp_server --http    # streamable HTTP on :8765/mcp, bearer MCP_AUTH_TOKEN
```

Every call acts as `MCP_USER_EMAIL`. With `AUTH_REQUIRED=true` a tool only reaches projects that user belongs to, and a
viewer cannot use the one write tool. Every tool returns the standard agent envelope (status, summary, result,
confidence, sources). A tool for an agent the administrator switched off returns status `disabled`.

| Tool | What it does | Changes data |
|---|---|---|
| `list_packages` | Packages with status and deadlines | no |
| `list_bids` | Bids received and vendors not yet submitted (sealed bids show only who and when) | no |
| `create_bid_invites` | Drafts invites. With `confirm=false` (default) nothing is created and nothing is sent. With `confirm=true` the invites are created but never emailed; sending is done from the package page | only with `confirm=true` |
| `assess_vendor` | A2 trust checks for a bidder, with each check's source and any NOT_CHECKED reason | runs checks |
| `level_bids` | A3 leveled comparison and recommendation (the award stays a human decision) | runs agent |
| `check_submittal` | A4 requirement-by-requirement verdicts from the rules engine | runs agent |
| `predict_lead_time` | A5 P10/P50/P90 weeks with the method used | runs agent |
| `get_watch_events` / `get_route_alerts` | A6 events with source URLs and times | no |
| `assess_delivery_risk` | A7 chance of missing the need-by date; optional `what_if` overrides run as pure computation | no |
| `find_alternatives` | A8: only products from the datasheet library, with days saved when the project network is known | runs agent |
| `latest_safe_po_date` | A7: the last date a PO can be placed and still arrive on time (P80) | no |
| `get_item_passport` | Ordered passport events for an item | no |
| `explain_decision` | Who decided, on which inputs (hash), versions, and whether the facts changed since (STALE). Approving or awarding is never possible over MCP | no |
| `ask_why` | Verified answer with citations, or an abstention | no |

#### Document tools

Documents are uploaded in the app (or `POST /api/v1/projects/{id}/files`); MCP tools refer to them by id:

- `check_submittal(project_id, spec_document_id, submittal_document_id, item_code)` compares a stored submittal with its spec.
- Scanned pages read at low confidence are reported on the document (`meta.ocr_low_confidence_pages`) and in the upload response.
- Attachments of a type that is not read automatically (for example a DOCX or an image) are kept and returned as `warnings`; nothing is ignored silently.

### Honest by design

- No tool awards, approves, sends an email or places an order.
- `create_bid_invites` says plainly whether anything was created (`created`) and that nothing was sent (`sent: false`).

### Private deployment (local AI)

`make local-ai` starts the stack with Ollama (`LLM_MODE=local`, models set by `LOCAL_MODEL_*`) and pulls the models
once. After that it needs no network. `make eval-real EVAL_FLAGS=--llm` scores the real quotes with the model.

| Reading | Accuracy on the 8 real quotes | Seconds per bid | Hardware |
|---|---|---|---|
| Rules only (`LLM_MODE=off`) | 104/104 values (development set, [report](docs/eval/REAL_PUBLIC.md)) | median 0.7, max 49.7 (108-page file with OCR) | Intel Core i5-1240P, 16 GB RAM, no GPU |
| Local model (Ollama) | not measured | not measured | not run: the model download is several GB and needs the owner's go-ahead |
| Cloud model | not measured | not measured | not run: no provider key approved |

### Connect a mailbox (bids and shipping notices by email)

Settings → *Connect a mailbox*. QUVI only reads: it never sends, moves or deletes.

- **IMAP (any provider):** host, user and an app password. For Gmail, turn on IMAP, create an app password and use host
  `imap.gmail.com`. The settings card shows *Last checked hh:mm, N emails read*, or the error with a *Reconnect* button.
- **Gmail with OAuth (read-only scope `gmail.readonly`):**
  1. In Google Cloud, create an OAuth client of type "Web application".
  2. Add `<APP_BASE_URL>/api/v1/integrations/gmail/callback` as its redirect URI.
  3. Set `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` and `GMAIL_REDIRECT_URI` (the `GOOGLE_*` names also work), plus
     `TOKEN_ENCRYPTION_KEY`. Tokens are encrypted at rest.
  4. Open `/api/v1/integrations/gmail/connect` while signed in.
  5. Not tested against a live Google account in this build (needs the owner).

Emails are filed by themselves:

- A bid naming `RFQ-<package>` in the subject is filed to that package.
- A reply from an invited supplier answers their open questions and re-runs leveling.
- A shipping notice that names an item moves that item's expected arrival.
- Anything else waits in the *Intake inbox*.

### Demo material

- 5-minute demo script with the real public files: [docs/demo/DEMO_SCRIPT.md](docs/demo/DEMO_SCRIPT.md)
- Live demo video: https://youtu.be/Og2nWZT_kX4
- Pitch deck video: https://youtu.be/dpyoL4RB7K8
- Pitch deck: [docs/demo/QUVI_Hackathon_Deck.pptx](docs/demo/QUVI_Hackathon_Deck.pptx)

## Security and deployment

`docs/RUNBOOK.md` has the deploy, backup, secrets and rotation steps. Dependencies: pip-audit and npm audit report 0 known vulnerabilities. Deploy configs (`render.yaml`, `railway.json`, `deploy/`) are validated locally, never pushed.

All companies, products, people and news in the data are fictional and marked "(synthetic)".
