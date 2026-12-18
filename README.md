# OpsBridge

Support operations for a fintech: a ticket queue with AI-assisted triage, SLA
monitoring and the analytics a support lead actually needs.

A customer message arrives — from the API, or from the CRM integration service.
A model predicts the customer's intent, recommends a priority and an owning
team. The ticket lands in an agent's queue, where a human confirms or corrects
that recommendation. Deadlines are tracked. Everything that changes is recorded.

```
┌────────────────────┐        ┌──────────────────────────────────────────┐
│  React + TS        │  HTTP  │  FastAPI                                 │
│  agent &           │◀──────▶│  JWT auth · RBAC · tickets · analytics   │
│  supervisor UI     │        └───────┬──────────────────┬───────────────┘
└────────────────────┘                │                  │
                                      ▼                  ▼
                              ┌───────────────┐   ┌──────────────┐
                              │  PostgreSQL   │   │ Redis + RQ   │
                              │  tickets,     │   │  job queue   │
                              │  predictions, │   └──────┬───────┘
                              │  audit trail  │          │
                              └───────────────┘          ▼
                                      ▲        ┌──────────────────────┐
                                      └────────│  ML worker           │
                                               │  TF-IDF + logistic   │
                                               │  regression          │
                                               └──────────────────────┘
                                      ▲
                                      │  POST /api/v1/webhooks/crm
                                      │  HMAC-signed, idempotent
                              ┌───────┴────────────┐
                              │  Node / Express    │
                              │  mock CRM          │
                              │  (duplicates +     │
                              │   failures on      │
                              │   purpose)         │
                              └────────────────────┘
```

## Problem statement and business use case

**Problem.** A fintech support team receives every customer message as free
text — from the app, email and a CRM — and has to decide, by hand, what the
customer wants, how urgent it is, which team owns it and whether the SLA clock
is about to run out. Triage is slow, inconsistent between agents, and invisible
to supervisors: nobody can say how many tickets are at risk, where the recurring
problems are, or whether the AI that was bolted on is actually helping.

**Business use case.** OpsBridge is the support-operations layer for that team:

- **Faster, consistent triage** — a classifier maps each message to one of 77
  banking intents and the priority/team rules turn that into a routing
  recommendation, so an agent starts from a suggestion instead of a blank page.
- **Trustworthy automation** — low-confidence predictions are flagged and never
  applied automatically; predictions are immutable and every human correction is
  recorded next to the original, producing audit-ready data for future retraining.
- **Operational visibility** — SLA risk is computed from the clock on every read,
  and the supervisor dashboard reports ticket volume, SLA compliance, average
  resolution time, top intents and the **AI override rate** — the real cost of
  the model's mistakes.
- **Realistic integration boundary** — a separate CRM simulator exercises signed,
  idempotent webhooks with duplicate delivery and transient failures, the way a
  production integration behaves.

**Who uses it:** support agents (work the queue, review and correct predictions),
supervisors (assign work, monitor SLAs and analytics) and admins (manage users
and integrations).

## The rule the design turns on

**The model recommends; a human decides.**

An uncertain prediction is never allowed to make a consequential decision on its
own. Concretely, in code rather than in a slide:

- A prediction below `CONFIDENCE_THRESHOLD` is stored with
  `is_low_confidence = true` and does **not** set the ticket's priority. The
  ticket is parked for human review.
- `predictions` rows are immutable. There is no update path for them anywhere in
  the application.
- A correction is a separate `ticket_events` row of type `prediction_overridden`
  carrying the predicted value, the corrected value, the model's confidence and
  the reviewer. Both halves of the pair survive, which is what would make the
  data usable for retraining.
- The dashboard surfaces the resulting cost honestly, as *AI override rate* — the
  share of classified tickets a human changed.

## What's here

| Feature | Where |
|---|---|
| Create, filter, sort, paginate tickets | `services/api/app/api/v1/routers/tickets.py`, `apps/web/src/features/tickets/` |
| AI intent classification | `ml/training/train.py`, `services/worker/jobs/classify_ticket.py` |
| Stateless classification endpoint | `POST /api/v1/predict`, `routers/predict.py` |
| Priority recommendation and escalation | `services/worker/classifier/priority.py` |
| Human review and correction | `POST /api/v1/tickets/{id}/feedback`, `PredictionPanel.tsx` |
| SLA deadlines and risk | `services/api/app/services/sla_service.py` (computed on read, never a stale flag) |
| Attachments (private storage) | `services/api/app/integrations/storage.py`, `attachment_service.py` |
| Registration and login | `POST /api/v1/auth/register`, `/auth/login`, `core/security.py` |
| Analytics | `services/api/app/services/analytics_service.py`, `AnalyticsPage.tsx` |
| Assignment and history | `assign_ticket()` in `ticket_service.py` |
| Audit trail | `ticket_events`, written in the same transaction as every change |
| External integration | `services/mock-crm/`, `webhooks.py`, `webhook_service.py` |
| Role-based access | `services/api/app/core/permissions.py` |

## Technology stack

| Layer | Technology | Used for |
|---|---|---|
| Frontend | React 18, TypeScript, Vite, TanStack Query, React Router, Tailwind CSS, Recharts | Agent queue, ticket workspace, prediction review, supervisor analytics |
| API | Python 3.12, FastAPI, Pydantic v2, SQLModel, Alembic, Uvicorn | Auth, RBAC, ticket workflow, analytics, webhooks, attachments |
| ML service | scikit-learn (TF-IDF + Logistic Regression), joblib, NumPy | Intent classification, priority/team recommendation, evaluation |
| Worker & queue | RQ, Redis 7 | Asynchronous classification, SLA breach sweep |
| Data | PostgreSQL 16 (psycopg 3) | System of record: tickets, immutable predictions, audit trail |
| Integration simulator | Node.js 20, Express, TypeScript, Vitest | Mock CRM with HMAC-SHA256 signing, retries and fault injection |
| Auth & security | JWT (PyJWT), Argon2id (pwdlib), HMAC-SHA256 webhooks | Role-based access, token auth, signed webhook ingestion |
| Object storage | Local filesystem (dev), Amazon S3 (production) | Private ticket attachments and the model artifact |
| Infrastructure | Terraform, AWS EC2/ECR/EBS/SSM/CloudWatch/S3; ECS Fargate + RDS + ElastiCache + ALB (extension), Docker Compose, Caddy | Deployment, TLS, secrets, logging and alerting |
| Testing & CI | pytest, Playwright, Vitest, k6, Ruff, mypy, tsc, GitHub Actions | Unit, integration, E2E, load tests and pipelines |

## Quickstart

Requires Docker with Compose v2. Nothing else needs to be installed on the host.

```bash
cp .env.example .env      # or: make env
make up                   # build + start db, redis, api, worker, mock-crm, web
make seed                 # users, SLA policies, ~120 demo tickets
```

Then:

| Service | URL |
|---|---|
| Web app | http://localhost:5173 |
| API docs (OpenAPI) | http://localhost:8000/docs |
| Health | http://localhost:8000/health |
| Mock CRM | http://localhost:3001/health |

Seeded accounts (passwords come from `.env`, defaults shown in `.env.example`):

| Role | Email |
|---|---|
| Admin | `admin@opsbridge.dev` |
| Supervisor | `supervisor@opsbridge.dev` |
| Agent | `agent@opsbridge.dev`, `agent2..4@opsbridge.dev` |

Sign in as the **supervisor** to see analytics and assigning; as an **agent** to
see the queue scoped to your own work and the unclaimed tickets.

### Make targets

```
make up        build and start everything         make test      API + ML suites
make down      stop and remove volumes            make lint      ruff, mypy, tsc
make migrate   apply Alembic migrations           make fmt       auto-format
make seed      seed users, policies, tickets      make train     fetch data + train classifier
make logs      tail every service                 make fetch-data  download Banking77 splits
make e2e       Playwright, against a live stack   make eda       explore the dataset
                                                  make evaluate  evaluate the artifact
```

## The model

The numbers here are measured, not asserted. Training writes them to
`ml/artifacts/model.json`; read the file rather than trusting this README.

```bash
make eda        # class balance, message lengths, frequent words, confusable intents
make train      # fetch BANKING77, compare three models, report test metrics + latency
make evaluate   # reload the artifact, per-intent report and confusion matrix
```

- **Data.** [BANKING77](https://huggingface.co/datasets/PolyAI/banking77) —
  13,083 short online-banking support queries across 77 intents, licensed
  CC BY 4.0. Fetched on demand; nothing large is committed to the repository.
- **Splits.** The official train/test split is preserved. The validation set is
  carved out of *train* only, and the test split is scored exactly once, after
  hyperparameters are chosen. Mixing all rows and re-splitting would make the
  reported number incomparable with published results.
- **Three candidates, compared on the same features:** multinomial Naive Bayes
  (the honest baseline), logistic regression (calibrated, interpretable), and a
  calibrated linear SVM (often strongest on sparse TF-IDF). The winner is chosen
  on the validation split by macro F1. The comparison table for every candidate
  is written into `model.json`, so the choice is auditable rather than asserted.
- **Preprocessing is shared.** `services/worker/classifier/preprocess.py` holds
  `clean_text`, applied identically by training and by the predictor. Cleaning
  split across two implementations is the classic way a model quietly degrades
  in production; the preprocessing version is recorded in the artifact and the
  predictor warns on a mismatch.
- **Evaluation** reports accuracy, macro precision/recall/F1, per-intent
  precision/recall/support, the confusion matrix, and per-message inference
  latency measured one message at a time (the way the API actually calls it).
- **Serving.** The worker loads the artifact once per process and writes one
  prediction per `(ticket, model_version)` — enforced by a unique constraint, so
  a redelivered job is a no-op at the database level, not just in application
  code. `POST /api/v1/predict` exposes the same model statelessly for the UI's
  "check likely intent" button and for any client that wants a classification
  without creating a ticket.

If the artifact is missing, the worker logs exactly that and leaves the ticket in
`new`, and `/predict` returns `503` with the remedy in the message. It never
invents a prediction.

## Demonstrating the integration

The Node service stands in for the CRM a fintech would actually run. It is a
separate process in a different language on purpose: it forces a real HTTP
contract with signatures, retries and duplicate delivery.

```bash
# one ticket
curl -X POST localhost:3001/simulate/submit \
  -H 'content-type: application/json' \
  -d '{"description":"My card was stolen and is being used in another country","customer_id":"cust-42"}'

# a burst, with the default fault injection
curl -X POST localhost:3001/simulate/burst \
  -H 'content-type: application/json' -d '{"count":25,"delay_ms":30}'

# what the simulator has been doing
curl localhost:3001/simulate/status
```

Fault injection is controlled by `CRM_DUPLICATE_RATE` and `CRM_FAILURE_RATE` in
`.env` (defaults 0.15 and 0.10). Turn them up to make the interesting behaviour
obvious:

```bash
CRM_DUPLICATE_RATE=0.5 CRM_FAILURE_RATE=0.3 docker compose -f docker/compose.yaml up -d mock-crm
```

What the API does with that:

- **Duplicates.** The handler inserts `integration_events` first and treats a
  unique violation on `external_event_id` as "already seen", returning `200`
  with `duplicate: true` and the original ticket id. Insert-first rather than
  check-then-insert, because the latter races under concurrent redelivery.
- **Same ticket, new event id.** A second event carrying an `external_ref` that
  already exists is also reported as a duplicate — producers that retry with a
  fresh id are a real thing.
- **Transient failure.** A processing error returns `500` and marks the event
  `failed`. A redelivery of a *failed* event is retried rather than short-
  circuited, so a transient database blip does not permanently lose a ticket.
- **Transport failures.** The client retries 5xx and 429 with exponential
  backoff and jitter, honours `Retry-After`, and gives up on 4xx.
- **Signatures.** HMAC-SHA256 over `"{timestamp}.{raw_body}"` in
  `X-OpsBridge-Signature`. Stale timestamps are rejected, so a captured payload
  cannot be replayed indefinitely.

## Layout

```
apps/web/                 React + TypeScript dashboard
services/api/             FastAPI app, Alembic migrations, tests
services/worker/          RQ worker, classifier, shared text preprocessing, SLA sweep
services/mock-crm/        Node/Express CRM simulator
ml/                       data pipeline, EDA, training, evaluation, artifacts
infra/aws-ec2/            EC2 + ECR + EBS + SSM stack (the first deployment)
infra/aws/                ECS Fargate + RDS + ALB stack (the managed extension)
docker/compose.yaml       development stack
docker/compose.prod.yaml  production stack run on EC2
tests/e2e/                Playwright
tests/load/               k6
docs/                     architecture, schema, API, deployment, runbooks
```

## Screenshots and demo

Screenshots live in `docs/screenshots/` and the recorded walkthrough is linked
here once published. The end-to-end 2–4 minute demo journey — login, a ticket
arriving through the CRM simulator, AI intent and priority recommendation,
assignment, status update, analytics and AWS CloudWatch logs — is scripted
step by step in [`docs/demo-guide.md`](docs/demo-guide.md), including the exact
commands and what to show on screen.

| Screenshot | What it shows |
|---|---|
| `docs/screenshots/login.png` | Sign-in screen |
| `docs/screenshots/crm-simulator.png` | New ticket arriving via `/simulate/submit` |
| `docs/screenshots/ai-recommendation.png` | Predicted intent, confidence and runner-up |
| `docs/screenshots/priority-routing.png` | Recommended priority, team and assignment controls |
| `docs/screenshots/analytics.png` | Supervisor dashboard: SLA, volume, override rate |
| `docs/screenshots/cloudwatch-logs.png` | Structured application logs in AWS CloudWatch |

**Demo video:** _link to the 2–4 minute walkthrough (add after recording)_

## Testing

```bash
make test     # pytest (API) + pytest (ML)
make lint     # ruff, mypy, tsc for web and mock-crm
make e2e      # Playwright, against a running stack
```

Additional suites:

| Suite | Command | Needs |
|---|---|---|
| API (pytest, real PostgreSQL + Alembic migrations) | `make test-api` | Stack running (`make up`) |
| ML pipeline (splits, training, evaluation) | `make test-ml` | Docker; `make train` for the artifact |
| Mock CRM (Vitest: signing, retries, idempotency) | `cd services/mock-crm && npm test` | Node 20 |
| Web type check and build | `cd apps/web && npm run lint && npm run build` | Node 20 |
| End-to-end (Playwright) | `make e2e` | Stack running, `make seed`, model trained; `cd tests/e2e && npm install && npx playwright install chromium` first |
| Load (k6) | `k6 run tests/load/webhook_load.js -e BASE_URL=http://localhost:8000 -e EMAIL=supervisor@opsbridge.dev -e PASSWORD=SupervisorLocal123! -e WEBHOOK_SECRET=change-me-webhook-hmac-secret` | Stack running, k6 installed |
| Infrastructure validation | `terraform -chdir=infra/aws-ec2 init -backend=false && terraform -chdir=infra/aws-ec2 validate` | Terraform 1.9+ |

The API suite runs against real PostgreSQL, and creates its schema by running
the actual Alembic migration — so a migration that disagrees with the models
fails the build rather than slipping through. The tests worth reading first:

- `tests/test_webhooks.py` — duplicate delivery, tampering, retry-after-failure
- `tests/test_feedback.py` — the prediction survives a correction, byte for byte
- `tests/test_sla.py` — the at-risk boundary from both sides

## Deployment

Two stacks live side by side, for two different purposes:

| Path | Shape | Status |
|---|---|---|
| `infra/aws-ec2/` | One EC2 instance running the production Compose stack, images from ECR, Postgres on a dedicated EBS volume, secrets in SSM, logs in CloudWatch, TLS via Caddy | Written and validated; not applied |
| `infra/aws/` | Managed: ECS Fargate, RDS, ElastiCache, ALB | Written and validated; not applied |

The EC2 stack is the first deployment described in the project plan. The managed
stack is the production-style extension, kept because migrating to it is a
documented path rather than a rewrite. `docker/compose.prod.yaml` is what the
EC2 host runs, and it differs from the development stack in the ways that
matter: pinned images from ECR, no source mounts, no reload, data on an EBS disk
mounted into the container, ports 80/443 only.

Neither stack has been applied — `terraform validate` is the only thing that has
touched them. `docs/deployment.md` covers what applying creates, what it costs,
and what is still missing.

`docker/compose.yaml` is a development stack: the API runs with `--reload`, Vite
serves the UI, and the database port is published to the host. None of that
belongs in production.

## Known limitations

- The mock CRM is a simulator, not an adaptor for a named product. A real
  integration would need per-vendor auth and field mapping.
- The frontend types are hand-written against the OpenAPI schema rather than
  generated; they can drift, though `tsc` catches most of it.
- Low-confidence tickets are routed to a review queue but not *assigned* to a
  reviewer automatically — there is no reviewer scheduling or workload balancing.
- Registration is open and has no email verification or rate limiting. An agent
  account can be created by anyone who can reach the endpoint; a public
  deployment needs a captcha or an invite code in front of it.
- There is no ticket deletion. Closing is terminal, and the audit trail is
  append-only — deleting a ticket would break both.
- The EC2 stack is a single instance: a single point of failure that needs
  patching by hand.
- `agent2..4@opsbridge.dev` all share one seeded password; that is a demo
  convenience, not a user-management policy.
- No real CRM adaptor, no email/password reset flow, no file-virus scanning on
  attachments, and no online retraining loop.

## Future improvements

- **Close the feedback loop:** offline, human-triggered retraining on the
  reviewed `(predicted, corrected)` pairs with a shadow evaluation before
  promotion; add a model registry and artifact versioning.
- **Stronger model options:** compare sentence embeddings or a fine-tuned
  transformer against the TF-IDF baseline, with calibration and per-intent
  thresholds; keep the baseline as the benchmark.
- **Workload-aware routing:** assign low-confidence tickets to reviewers
  automatically, balance open tickets per agent and add team queues.
- **Production hardening:** WAF and rate limiting on login/`/predict`, invite
  codes or captcha on registration, scheduled RDS/EBS backups, ECS blue/green
  deploys and moving migrations to a one-off task.
- **Observability:** CloudWatch alarms for queue depth, worker failures, SLA
  compliance and override-rate drift; traces across API → queue → worker using
  the request id already propagated through logs.
- **Integration breadth:** real CRM connectors (Zendesk, Intercom, Salesforce)
  with OAuth and field mapping, plus outbound notifications.
- **Testing depth:** frontend component tests, model regression tests against a
  pinned evaluation set and load-test thresholds enforced in CI.

## Attribution

- **BANKING77** — PolyAI, licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Source:
  [`PolyAI/banking77`](https://huggingface.co/datasets/PolyAI/banking77).
- The repository layout and some infrastructure conventions were informed by
  the [FastAPI full-stack template](https://github.com/fastapi/full-stack-fastapi-template)
  (MIT). No template source is vendored; the ticket domain, ML pipeline,
  workflow, integration service and infrastructure are original to this project.

This project is MIT licensed — see [LICENSE](LICENSE).
