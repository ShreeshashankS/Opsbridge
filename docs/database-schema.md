# Database schema

PostgreSQL 16. Migrations are the only way the schema changes — `alembic upgrade
head` in the API container's entrypoint, and `make migrate` for an explicit run.

```
users ─────────────┐
  │                │
  │ actor_id       │ assigned_agent_id
  ▼                ▼
ticket_events ◀── tickets ──▶ assignments ◀── users (agent_id, assigned_by_id)
                    ▲
                    │ ticket_id
                predictions

sla_policies        (standalone reference table)
integration_events  (standalone ledger, ticket_id set on success)
```

## Tables

### `users`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `name` | varchar(120) | |
| `email` | varchar(255) | unique, lowercased on write |
| `role` | varchar(20) | `agent` \| `supervisor` \| `admin`, CHECK |
| `password_hash` | varchar(255) | Argon2id |
| `is_active` | boolean | inactive users hold no permissions |
| `last_login_at` | timestamptz | |
| `created_at` | timestamptz | |

### `tickets`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `customer_id` | varchar(64) | the CRM's identifier, not a real customer row |
| `subject`, `description` | varchar(255), text | |
| `priority` | varchar(20) | `low`\|`medium`\|`high`\|`urgent` |
| `status` | varchar(30) | see the transition table in `core/permissions.py` |
| `ai_suggested_priority` | varchar(20) | what the model recommended; never overwritten by an override |
| `priority_source` | varchar(20) | `provisional` \| `model` \| `operator` — who set the current priority. Classification may only replace `provisional`, which is how an operator's choice survives a later worker run |
| `current_intent` | varchar(100) | the intent in force — the prediction until a human corrects it |
| `assigned_agent_id` | UUID | FK `users.id` ON DELETE SET NULL |
| `source` | varchar(40) | `api` \| `crm` \| `seed` |
| `external_ref` | varchar(128) | unique; the producer's ticket identifier |
| `sla_deadline` | timestamptz | computed at creation from the priority policy |
| `first_response_at` | timestamptz | set on first transition to `in_progress` or first comment |
| `resolved_at` | timestamptz | |
| `created_at`, `updated_at` | timestamptz | |

Indexes: `status`, `priority`, `assigned_agent_id`, `current_intent`,
`(status, created_at)`, `(status, sla_deadline)`, unique `external_ref`.

Keeping `ai_suggested_priority` beside `priority` is what lets the UI show
"model said urgent, agent chose high" — and lets the override rate be computed
without reconstructing history.

### `predictions`

Immutable. There is no `UPDATE` for this table anywhere in the application.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `ticket_id` | UUID | FK `tickets.id` ON DELETE CASCADE |
| `predicted_intent` | varchar(100) | a BANKING77 label |
| `confidence` | double | probability of the top class |
| `runner_up_intent` | varchar(100) | shown to reviewers when the model is unsure |
| `runner_up_confidence` | double | |
| `is_low_confidence` | boolean | `confidence < CONFIDENCE_THRESHOLD` at prediction time |
| `model_version` | varchar(64) | e.g. `tfidf-lr-20261215-a1b2c3` |
| `created_at` | timestamptz | |

Constraints: `UNIQUE (ticket_id, model_version)` — the structural guarantee that
a redelivered job cannot double-classify. Index on `predicted_intent`.

### `ticket_events`

Append-only. Written in the same transaction as the change it describes.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `ticket_id` | UUID | FK, ON DELETE CASCADE |
| `actor_id` | UUID | FK `users.id` ON DELETE SET NULL; NULL means the system |
| `event_type` | varchar(40) | `created`, `updated`, `status_changed`, `assigned`, `prediction_created`, `prediction_overridden`, `comment_added`, `sla_breached`, `sla_at_risk` |
| `payload` | jsonb | event-specific detail |
| `created_at` | timestamptz | |

Index: `(ticket_id, created_at)` for the timeline, `event_type` for analytics.

The `prediction_overridden` payload is the reviewed training pair:

```json
{
  "prediction_id": "…",
  "model_version": "tfidf-lr-20261215-a1b2c3",
  "predicted_intent": "lost_or_stolen_card",
  "predicted_confidence": 0.61,
  "predicted_priority": "urgent",
  "corrected_intent": "declined_card_payment",
  "corrected_priority": null,
  "reason": "Customer clarified it was declined, not lost.",
  "reviewer_id": "…"
}
```

### `assignments`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `ticket_id` | UUID | FK, CASCADE |
| `agent_id` | UUID | FK `users.id`, CASCADE |
| `assigned_by_id` | UUID | FK `users.id`, SET NULL |
| `assigned_at` | timestamptz | |
| `unassigned_at` | timestamptz | NULL while the assignment is current |

Reassignment closes the previous row rather than deleting it — who held a ticket
and when is part of the audit trail. The *current* owner is denormalised onto
`tickets.assigned_agent_id` so the common list query needs no join.

### `sla_policies`

| Column | Type | Notes |
|---|---|---|
| `priority` | varchar(20) | unique |
| `response_deadline_minutes` | integer | |
| `at_risk_fraction` | double | default 0.25 — "the last quarter of the window" |
| `description` | text | |

Seeded by the initial migration so a fresh database has real deadlines:

| Priority | Window | At risk in the last |
|---|---|---|
| urgent | 60 min | 15 min |
| high | 240 min | 60 min |
| medium | 1440 min | 6 h |
| low | 4320 min | 21.6 h (fraction 0.30) |

### `ticket_attachments`

Metadata only — never the bytes, and never a user-supplied path.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `ticket_id` | UUID | FK, CASCADE |
| `filename` | varchar(255) | as supplied, for display only |
| `content_type` | varchar(120) | validated against an allowlist before storing |
| `size_bytes` | integer | capped at 10 MB |
| `storage_key` | varchar(512) | unique; generated as `{ticket_id}/{random}{ext}` |
| `storage_backend` | varchar(20) | `local` \| `s3` |
| `uploaded_by_id` | UUID | FK `users.id`, SET NULL |
| `created_at` | timestamptz | |

The key is generated rather than derived from the filename, so a filename such
as `../../etc/passwd` can never become a path component. Index:
`(ticket_id, created_at)`.

### `integration_events`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `external_event_id` | varchar(128) | **unique — the idempotency key** |
| `source` | varchar(40) | `crm` |
| `event_type` | varchar(60) | |
| `status` | varchar(20) | `received` \| `processed` \| `failed` |
| `payload` | jsonb | the delivery as received |
| `error` | text | set when processing failed |
| `ticket_id` | UUID | FK, SET NULL; set on success so replays can report the outcome |
| `received_at`, `processed_at` | timestamptz | |

## Conventions

- **UUID primary keys**, generated client-side, so an id exists before the flush.
- **`timestamptz` everywhere**, always UTC; the UI formats for display.
- **Enums as varchar + CHECK constraint.** Native Postgres enums make migrations
  painful (`ALTER TYPE` is not transactional in old versions) and buy little for
  a vocabulary this stable.
- **JSONB for event payloads**, because each event type carries different facts
  and a column per type would be mostly NULL.
- **Foreign keys on every relationship**, with an explicit `ON DELETE` policy
  chosen per case: `CASCADE` for children of a ticket, `SET NULL` where losing
  the reference should not lose the row.
