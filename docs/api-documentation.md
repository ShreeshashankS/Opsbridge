# API documentation

Base URL: `http://localhost:8000`. Interactive docs: `/docs` (Swagger) and
`/redoc`. OpenAPI schema: `/openapi.json`.

All endpoints are under `/api/v1` except `/health`. Requests and responses are
JSON. Authenticated endpoints take `Authorization: Bearer <access_token>`.

## Authentication

### `POST /api/v1/auth/register`

Public self-registration. Always creates an **agent** — the request model has no
`role` field, so an elevated account cannot be minted here. Supervisors and
admins are created by an admin through `POST /users`.

```bash
curl -X POST localhost:8000/api/v1/auth/register \
  -H 'content-type: application/json' \
  -d '{"name":"New Agent","email":"agent5@example.com","password":"a-long-password"}'
```

`201` with the user, `409` if the email is taken, `422` if the password is under
10 characters.

### `POST /api/v1/auth/login`

OAuth2 password form. `username` carries the email.

```bash
curl -X POST localhost:8000/api/v1/auth/login \
  -d 'username=supervisor@opsbridge.dev&password=SupervisorLocal123!'
```

### `POST /api/v1/auth/login/json`

Same, JSON body — what the web client uses.

```bash
curl -X POST localhost:8000/api/v1/auth/login/json \
  -H 'content-type: application/json' \
  -d '{"email":"supervisor@opsbridge.dev","password":"SupervisorLocal123!"}'
```

```json
{
  "access_token": "eyJ…",
  "refresh_token": "eyJ…",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": { "id": "…", "name": "Sam Whitfield", "email": "…", "role": "supervisor", "is_active": true, "created_at": "…" }
}
```

Both failures — unknown email and wrong password — return the identical `401`
with `"Incorrect email or password"`. No account enumeration.

### `POST /api/v1/auth/refresh`

```json
{ "refresh_token": "eyJ…" }
```

Access and refresh tokens are typed. An access token is rejected by `/refresh`
and a refresh token is rejected everywhere an access token is expected.

### `GET /api/v1/auth/me`

Returns the authenticated user.

## Classification

### `POST /api/v1/predict`

Stateless intent classification. Requires authentication (any role that can
create tickets). Creates **nothing** — an exploratory classification leaves no
trace in the queue.

```bash
curl -X POST localhost:8000/api/v1/predict \
  -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"message":"My card payment was declined"}'
```

```json
{
  "predicted_intent": "declined_card_payment",
  "suggested_intent": "declined_card_payment",
  "confidence": 0.81,
  "runner_up_intent": "declined_transfer",
  "runner_up_confidence": 0.06,
  "model_version": "logistic_regression-20261216-a1b2c3",
  "review_required": false,
  "threshold": 0.55
}
```

Below the threshold the endpoint **declines to recommend**:

```json
{
  "predicted_intent": null,
  "suggested_intent": "card_not_working",
  "confidence": 0.41,
  "model_version": "logistic_regression-20261216-a1b2c3",
  "review_required": true,
  "threshold": 0.55
}
```

`predicted_intent` is the field a caller may act on. `suggested_intent` is
always the model's best guess and is never a decision. `503` if no model
artifact is loaded, with the remedy in the message.

## Tickets

### `POST /api/v1/tickets`

Requires `TICKETS_CREATE` (all roles). Returns `201` when classification ran
synchronously, `202` when it was queued.

```bash
curl -X POST localhost:8000/api/v1/tickets \
  -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"customer_id":"cust-42","subject":"Card stolen","description":"My card was stolen on the bus."}'
```

| Field | Type | Notes |
|---|---|---|
| `customer_id` | string | required |
| `subject` | string | required, ≤255 |
| `description` | string | required, ≤10 000 |
| `priority` | enum | optional. When supplied, the model never overwrites it |
| `source` | string | default `api` |

### `GET /api/v1/tickets`

Requires `TICKETS_READ`. Agents see their own tickets plus the unassigned queue;
supervisors and admins see everything. The scoping is applied in SQL, so `total`
always matches what the caller may see.

| Query | Notes |
|---|---|
| `status` | repeatable: `?status=new&status=triaged` |
| `priority` | repeatable |
| `intent` | exact intent match |
| `assigned_agent_id` | UUID |
| `unassigned` | boolean |
| `sla_status` | `breached` \| `at_risk` \| `on_track` \| `met` \| `open` |
| `search` | matches subject or description |
| `sort` | `created_at`, `updated_at`, `sla_deadline`, `priority`, `status`, prefix `-` for descending |
| `limit`, `offset` | `limit` ≤ 200, default 25 |

```json
{ "items": [ … ], "total": 128, "limit": 25, "offset": 0 }
```

### `GET /api/v1/tickets/{id}`

Returns the ticket plus `prediction`, `events` (the full timeline) and
`is_overridden`.

```json
{
  "id": "…",
  "subject": "Card stolen",
  "priority": "urgent",
  "status": "triaged",
  "current_intent": "lost_or_stolen_card",
  "ai_suggested_priority": "urgent",
  "sla": { "status": "on_track", "deadline": "…", "minutes_remaining": 47, "policy_minutes": 60 },
  "prediction": {
    "predicted_intent": "lost_or_stolen_card",
    "confidence": 0.82,
    "runner_up_intent": "card_not_working",
    "runner_up_confidence": 0.05,
    "is_low_confidence": false,
    "model_version": "tfidf-lr-20261215-a1b2c3",
    "created_at": "…"
  },
  "events": [ … ],
  "is_overridden": false
}
```

### `PATCH /api/v1/tickets/{id}`

Requires `TICKETS_UPDATE`. All fields optional; a no-op update writes no event.
Changing `priority` recomputes `sla_deadline` from the ticket's creation time and
the new policy.

```json
{ "status": "in_progress", "priority": "high" }
```

Invalid transitions return `422` with `Cannot move a ticket from 'triaged' to 'resolved'`.

### `POST /api/v1/tickets/{id}/assign`

Requires `TICKETS_ASSIGN` (supervisor, admin).

```json
{ "agent_id": "…" }
```

Moves `new`/`triaged` tickets to `assigned`, closes the previous assignment row,
appends an `assigned` event.

### `POST /api/v1/tickets/{id}/feedback`

The human-in-the-loop endpoint. Records a correction of the model's intent and/or
priority. **Never mutates the `predictions` row.**

```json
{
  "corrected_intent": "declined_card_payment",
  "corrected_priority": "high",
  "reason": "Customer clarified it was declined, not lost."
}
```

At least one correction is required; an empty body returns `422`. The response is
the updated ticket; the correction itself is visible in `events` as
`prediction_overridden` with both values.

### `POST /api/v1/tickets/{id}/comments`

```json
{ "body": "Contacted the customer; replacement card ordered." }
```

Returns `201` with the `comment_added` event. Sets `first_response_at` if unset.

## Analytics

Both require `ANALYTICS_READ` (supervisor, admin).

### `GET /api/v1/analytics/summary`

```json
{
  "total_tickets": 128,
  "open_tickets": 61,
  "unresolved_low_confidence": 7,
  "by_status": [{ "status": "triaged", "count": 22 }],
  "by_priority": [{ "priority": "urgent", "count": 14 }],
  "top_intents": [{ "intent": "card_arrival", "count": 19 }],
  "volume_by_day": [{ "date": "2026-12-01", "count": 24 }],
  "average_resolution_minutes": 312.4,
  "override_rate": 0.18,
  "predictions_last_24h": 96,
  "generated_at": "…"
}
```

`unresolved_low_confidence` is the review backlog created by the
human-in-the-loop rule. `override_rate` is the share of classified tickets a
human corrected. `volume_by_day` covers 14 days and includes empty days, so the
series has no false gaps.

### `GET /api/v1/analytics/sla`

```json
{
  "open_tickets": 61,
  "breached_tickets": 4,
  "at_risk_tickets": 9,
  "met_tickets": 53,
  "compliance_rate": 0.93,
  "by_priority": [
    { "priority": "urgent", "open_tickets": 6, "breached": 2, "at_risk": 3, "compliance_rate": 0.86 }
  ],
  "generated_at": "…"
}
```

Risk is computed at request time, not read from a stored flag.

## Webhooks

### `POST /api/v1/webhooks/crm`

No bearer token — the caller is a system, so it authenticates with HMAC.

Header: `X-OpsBridge-Signature: t=<unix>,v1=<hex hmac-sha256 over "{t}.{raw_body}">`

```bash
BODY='{"event_id":"evt-1","event_type":"ticket.created","ticket":{"customer_id":"cust-1","subject":"Card stolen","description":"…","external_ref":"crm-1"}}'
TS=$(date +%s)
SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$WEBHOOK_HMAC_SECRET" -hex | sed 's/^.* //')
curl -X POST localhost:8000/api/v1/webhooks/crm \
  -H "X-OpsBridge-Signature: t=$TS,v1=$SIG" -H 'content-type: application/json' -d "$BODY"
```

| Status | Meaning |
|---|---|
| `200` `{duplicate:false}` | New event, ticket created |
| `200` `{duplicate:true}` | Seen before; original `ticket_id` and `status` returned |
| `401` | Missing, malformed, stale or mismatched signature |
| `422` | Signature valid, payload schema invalid |
| `500` | Recorded then failed. Redelivery **reprocesses** the event |

Duplicate detection is by `external_event_id`, with `external_ref` as a second
guard for producers that retry with a fresh id.

## Users

| Endpoint | Permission |
|---|---|
| `GET /api/v1/users` | `USERS_READ` (supervisor, admin) — the assignment picker |
| `POST /api/v1/users` | `USERS_MANAGE` (admin) |
| `PATCH /api/v1/users/{id}` | `USERS_MANAGE` (admin) |

An admin cannot deactivate their own account (`422`).

## Attachments

### `POST /api/v1/tickets/{id}/attachments`

`multipart/form-data`, field name `file`. Max 10 MB. Permitted types: PNG, JPEG,
GIF, WebP, PDF, plain text, CSV, ZIP.

```bash
curl -X POST localhost:8000/api/v1/tickets/$ID/attachments \
  -H "Authorization: Bearer $TOKEN" -F "file=@statement.pdf"
```

`201` with `{id, filename, content_type, size_bytes, ...}`; `413` if too large;
`422` for a disallowed content type or an empty file. Uploading appends an
`attachment_added` event to the audit trail.

Files are private. The storage key is generated (`{ticket_id}/{random}.ext`) and
never contains the supplied filename, so a name like `../../etc/passwd` cannot
become a path. Access is only ever through this API:

### `GET /api/v1/tickets/{id}/attachments`

Lists metadata (never the bytes).

### `GET /api/v1/tickets/{id}/attachments/{attachment_id}`

Streams the file with `Cache-Control: private, no-store` and
`X-Content-Type-Options: nosniff`. With `STORAGE_BACKEND=s3` the API returns a
`307` to a short-lived signed URL instead, so the bytes never transit the
application. Access is re-checked before either path, which is what makes the
storage private rather than merely unlisted.

## Error handling

| Status | Shape |
|---|---|
| `401` | `{"detail": "Not authenticated"}` / `{"detail": "Token has expired"}` |
| `403` | `{"detail": "Your role ('agent') is not permitted to perform this action (tickets:assign)"}` |
| `404` | `{"detail": "Ticket … not found"}` |
| `422` | FastAPI validation errors, or a domain error such as an invalid transition |
| `500` | `{"detail": "An internal error occurred…", "request_id": "…"}` |

Every response carries `X-Request-ID`, which also appears on every server log
line for that request.

## Health

`GET /health` → `{"status": "ok"|"degraded"|"unhealthy", "database", "redis", "model", "version"}`

`503` only when the database is unreachable. Redis or model problems report
`degraded` — reads and writes still work, only automatic classification does not.
