# OpsBridge — demo guide (2–4 minute walkthrough)

This is the end-to-end journey to record for the project demo video and to use
as a manual verification script. Every step lists the exact command or UI
action and what you should see.

**Before you start (once):**

```bash
cp .env.example .env
make up          # db, redis, api, worker, mock-crm, web
make seed        # users, SLA policies, ~120 demo tickets
make train       # fetches BANKING77 and writes ml/artifacts/model.joblib
```

> `make train` is required before the worker can classify anything — without
> the artifact the worker logs a clear error and leaves tickets in `new`.

> **Roles:** the full journey includes assigning a ticket, which is a
> supervisor permission. Sign in as the seeded supervisor
> (`supervisor@opsbridge.dev` / `SupervisorLocal123!`). An agent
> (`agent@opsbridge.dev` / `AgentLocal123!`) can do every other step and sees
> only the unassigned queue plus their own tickets, but the "Assigned agent"
> control is hidden for them.

---

## 1. Login as a support agent / supervisor

Open **http://localhost:5173** and sign in with:

| Field | Value |
|---|---|
| Email | `supervisor@opsbridge.dev` |
| Password | `SupervisorLocal123!` |

**Show:** the Tickets queue loads with seeded tickets, status chips, priority
tags, SLA badges and the signed-in user in the header.

> If recording strictly as an agent, use `agent@opsbridge.dev` /
> `AgentLocal123!` for steps 1–4 and 6–7, and note that assignment (step 5) is a
> supervisor action.

## 2. Receive a new ticket through the CRM simulator

From the terminal, submit one ticket through the mock CRM:

```bash
./scripts/simulate.sh one "My card was stolen on the train and I am being charged in another country"
```

**Show:** the JSON response with `status: "delivered"` and a `ticketId`
(the simulator logs the request id too). In the browser, go to Tickets, sort by
newest (default) and open the new ticket. It was created with `source: crm`.

Optional — demonstrate the integration's fault tolerance:

```bash
./scripts/simulate.sh burst 25
./scripts/simulate.sh status
```

The simulator injects duplicates and transient failures (`CRM_DUPLICATE_RATE`,
`CRM_FAILURE_RATE`); duplicates are absorbed by the API and reported as
`duplicate: true` without creating a second ticket.

## 3. Show the AI intent prediction

On the ticket detail page, look at the **AI recommendation** panel:

- **Predicted intent** (e.g. *Lost or stolen card*) and the confidence bar
- **Runner-up** intent with its confidence, when present
- `is_low_confidence` warning if confidence is below `CONFIDENCE_THRESHOLD`
  (0.55) — in that case the recommendation was **not** applied automatically

**Show:** model version in the panel header (matches `ml/artifacts/model.json`),
and optionally a live check without creating a ticket:

```bash
curl -s -X POST localhost:8000/api/v1/predict \
  -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"text":"My card was swallowed by the ATM this morning"}'
```

## 4. Show the priority recommendation

In the **Routing** panel and the ticket header:

- **Priority** tag shows the applied priority; if the model's suggestion was
  not applied (low confidence), the panel shows *Model suggested …*
- **Details** shows current intent, model intent and the SLA deadline
- The **AI recommendation** panel lets a reviewer correct the intent/priority
  with a reason; the original prediction is preserved in the Activity timeline
  as a `prediction_overridden` event

**Show:** the priority recommendation and the audit trail entry if you record a
correction (this is the "model recommends, human decides" rule in action).

## 5. Assign it to an agent

In **Routing → Assigned agent**, choose an agent (e.g. *Priya Raman*).

**Show:** the status moves to `assigned`, the header updates, and the Activity
timeline records the assignment. (Supervisor/admin only.)

## 6. Update the ticket status

In **Routing → Move to status**, move the ticket through the workflow, e.g.
`assigned → in_progress → resolved` (or `waiting_customer`). Only legal
transitions are offered; anything else is a `422` from the API.

**Show:** the status chip, the SLA badge, and the Activity timeline with each
change attributed to you. Adding a comment also sets the first-response time.

## 7. Display the dashboard analytics

Click **Analytics** in the header (visible to supervisors/admins).

**Show:**

- KPI tiles: open tickets, awaiting human review, SLA breached/at risk, SLA
  compliance, average resolution, **AI override rate**
- Ticket volume and SLA compliance charts, priority mix and top intents
- The newly created ticket is reflected in the open count; the review
  correction (if made) moves the override rate

## 8. Show application logs in AWS CloudWatch

The EC2 deployment (`infra/aws-ec2/`) ships container logs to the CloudWatch log
group `/opsbridge/<environment>/app` via the CloudWatch agent, in structured
JSON with a `request_id` on every line.

**Requires the EC2 stack to be applied first** — see
[`docs/deployment.md`](deployment.md#applying-it) for `terraform apply`, pushing
images and syncing the model artifact to S3. Once deployed:

```bash
# Live tail of the log group
aws logs tail /opsbridge/production/app --follow --region us-east-1

# Recent API lines, readable
aws logs tail /opsbridge/production/app --since 15m --region us-east-1 --format short

# Find the request that created the ticket (quote the X-Request-ID from the API response)
aws logs filter-log-events \
  --log-group-name /opsbridge/production/app \
  --filter-pattern '"request_id"' \
  --region us-east-1 | grep <request-id>
```

**Show:** a ticket request logged by the API (`POST /api/v1/tickets` /
`/api/v1/webhooks/crm`), the worker's classification log, and the correlation
via `request_id`.

> **Log format caveat (from `docs/deployment.md`):** the CloudWatch agent tails
> Docker's `json-file` logs, so each record arranges fields under a nested `log`
> key. In the console, expand the record or use CloudWatch Logs Insights:
>
> ```
> fields @timestamp, @message
> | filter @message like /request_id/
> | sort @timestamp desc
> | limit 50
> ```

If the EC2 stack is not deployed for the recording, show the local equivalent
as an interlude and clearly label it as local Docker logs:

```bash
make logs
docker compose -f docker/compose.yaml logs -f api worker
```

---

## Suggested timing (≈3 minutes)

| Time | Step |
|---|---|
| 0:00–0:15 | Intro: what OpsBridge is, the "model recommends, human decides" rule |
| 0:15–0:35 | 1. Login |
| 0:35–1:00 | 2. CRM simulator submits a ticket; open it |
| 1:00–1:25 | 3. AI intent prediction and confidence |
| 1:25–1:50 | 4. Priority recommendation + review/correction |
| 1:50–2:10 | 5. Assign to an agent |
| 2:10–2:25 | 6. Update status |
| 2:25–2:50 | 7. Analytics dashboard |
| 2:50–3:15 | 8. CloudWatch logs |
| 3:15–3:30 | Outro: tests/CI, architecture, deployment paths |

## Capturing screenshots

Save the screenshots referenced in the main README into `docs/screenshots/`:

1. `login.png` — `/login`
2. `crm-simulator.png` — terminal output of `./scripts/simulate.sh one "..."`
3. `ai-recommendation.png` — the AI recommendation panel on the ticket
4. `priority-routing.png` — the Routing panel showing priority/assignment
5. `analytics.png` — the Analytics dashboard
6. `cloudwatch-logs.png` — CloudWatch log group or Logs Insights query
