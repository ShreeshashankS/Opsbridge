# Architecture

## Shape

Six processes, two data stores, one shared domain model.

| Process | Responsibility | Scales on |
|---|---|---|
| `web` | React SPA. Renders the queue, the review workflow, analytics. | static hosting |
| `api` | FastAPI. Auth, ticket CRUD, workflow rules, analytics, webhooks. | request rate |
| `worker` | RQ consumer. Classifies tickets, sweeps SLA breaches. | queue depth |
| `mock-crm` | Node/Express. Simulates the external ticketing system. | demo only |
| `db` | PostgreSQL 16. The system of record. | read replicas |
| `redis` | RQ queue. Not a source of truth. | — |

Why four services rather than one: the worker must scale and fail independently
of the API (a model load is slow and memory-heavy; a request is neither), and the
integration boundary only proves anything if it is a real network boundary. Why
not more: splitting auth, tickets and analytics into separate services would add
deployment surface without adding a single capability this application needs.

## The ticket lifecycle

```
              POST /tickets, POST /webhooks/crm
                            │
                            ▼
                    ┌───────────────┐
                    │  new          │  priority provisional (medium)
                    └───────┬───────┘  unless the operator supplied one
                            │ RQ: classify_ticket
                            ▼
                 ┌──────────────────────┐
                 │ prediction written   │
                 │ confidence ≥ thresh? │
                 └────┬─────────────┬───┘
             yes      │             │  no
                      ▼             ▼
              ┌──────────────┐  ┌────────────────────────┐
              │   triaged    │  │ triaged, flagged       │
              │ priority set │  │ low-confidence:        │
              └──────┬───────┘  │ priority NOT applied   │
                     │          └───────────┬────────────┘
                     └──────────┬───────────┘
                                ▼ supervisor assigns
                          ┌───────────┐
                          │ assigned  │
                          └─────┬─────┘
                                ▼
                    in_progress ⇄ waiting_customer
                                ▼
                            resolved → closed
```

Transitions are an explicit table (`core/permissions.py: ALLOWED_TRANSITIONS`).
Anything not in the table is a `422`. That is deliberate: if a ticket can jump
from `new` straight to `closed`, the funnel analytics stop meaning anything.

## Where the AI sits

The model occupies exactly one narrow step — mapping text to an intent — and
everything downstream of it is a recommendation subject to human confirmation.

```
text ──▶ TfidfVectorizer ──▶ LogisticRegression ──▶ {intent, confidence}
                                                          │
                                    ┌─────────────────────┘
                                    ▼
                     priority.py: intent → priority + team
                                 (+ keyword escalation, raise-only)
                                    │
                                    ▼
                          recommendation recorded, applied only
                          when the model is confident
```

Two properties matter more than accuracy here:

1. **Predictions are immutable.** `predictions` has no update path in the
   application. A correction is a separate `ticket_events` row containing both
   the predicted and corrected value. Without that, the "reviewed pair" training
   data this system produces would be worthless.
2. **Idempotence is enforced by the database.** `UNIQUE (ticket_id,
   model_version)` means a redelivered queue job cannot produce a second
   prediction, regardless of what the application layer does.

## Webhook ingestion

The integration path is where most real systems break, so it is built around one
invariant: **the insert is the deduplication.**

```
delivery ──▶ verify HMAC ──▶ INSERT integration_events
                                   │
                    ┌──────────────┴───────────────┐
              unique violation                 success
                    │                              │
        ┌───────────┴──────────┐                   ▼
     status=failed         otherwise        create ticket + mark
        │                      │            processed (one commit)
        ▼                      ▼                   │
   reprocess              return duplicate:true    ▼
                                                   200
```

- Checking for existence before inserting would race: two concurrent deliveries
  both see "absent". The unique constraint decides, atomically, exactly once.
- The ticket and the `processed` mark share one transaction, so a crash between
  them cannot leave an event recorded as received with no ticket.
- A *failed* event is retried on redelivery. "We recorded it but could not act on
  it" is precisely the state a retry should repair; short-circuiting would lose
  the ticket permanently.
- Signatures cover `{timestamp}.{raw_body}`, so editing the body invalidates the
  signature and a captured request expires.

## SLA evaluation

Risk is **computed on read**, not stored:

```
resolved_at ≤ deadline             → met
resolved_at >  deadline            → breached
open, now ≥ deadline               → breached
open, remaining ≤ fraction×window  → at_risk
otherwise                          → on_track
```

A stored flag is wrong the instant the clock moves past a deadline and nothing
has run to update it. Deriving from `now` means the dashboard cannot be stale.
The audit trail still needs historical facts, so a periodic sweep writes one
`sla_breached` event per ticket — idempotent, because it skips tickets that
already have one.

## Failure behaviour

| Failure | What happens |
|---|---|
| Redis down | Ticket creation still succeeds; classification is not queued. Ticket stays `new`. Health reports `degraded`. |
| Worker down | Queue grows; tickets accumulate in `new`; SLA risk is still computed correctly on read. |
| Model artifact missing | Worker logs the exact remedy and fails the job. It does not fabricate predictions. |
| Database down | `/health` returns 503; the load balancer removes the task. |
| CRM sends garbage | Signature or schema validation rejects with 401/422; nothing is written. |
| Duplicate webhook | Absorbed by the unique constraint; the original outcome is returned. |

## Deliberate non-goals

- No service mesh, no message broker beyond Redis, no event sourcing. The audit
  trail is an append-only table, which is enough for this domain.
- No online learning. Corrections are captured, not consumed; retraining is an
  offline, human-triggered step. Automatically retraining on a stream of
  corrections from a handful of agents would drift toward their individual
  labelling habits.
