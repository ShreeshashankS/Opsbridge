# Runbook: SLA breach or compliance drop

## Symptoms

- Dashboard "SLA breached" is non-zero and rising.
- `GET /api/v1/analytics/sla` shows `compliance_rate` falling below the 90% target
  drawn on the analytics chart.
- A customer complains about a response time.

## Understand what you are looking at first

SLA risk is computed **on read** from `sla_deadline` and the current clock — it is
never a stored flag. So the numbers on the dashboard are current by construction;
there is no "the sweep has not run" explanation for a breach count.

The stored artifact is the audit record: one `sla_breached` event per breached
ticket, written by the periodic sweep. Its absence means the sweep has not run,
not that the breach did not happen.

| State | Meaning |
|---|---|
| `on_track` | More than `at_risk_fraction` of the window remains |
| `at_risk` | Inside the last quarter of the window, not yet due |
| `breached` | Deadline has passed (or the ticket was resolved late) |
| `met` | Resolved on or before the deadline |

Windows come from `sla_policies`: urgent 60 min, high 4 h, medium 1 day, low 3 days.

## Triage

```bash
# Which tickets are at risk right now?
curl -s -H "Authorization: Bearer $TOKEN" \
  'localhost:8000/api/v1/tickets?sla_status=on_track&priority=urgent&limit=50'

# Breached and still open
curl -s -H "Authorization: Bearer $TOKEN" \
  'localhost:8000/api/v1/tickets?sla_status=breached&limit=50'
```

Then look at the shape of the problem:

```sql
-- Breaches by priority, last 7 days
SELECT t.priority, count(*)
FROM ticket_events e
JOIN tickets t ON t.id = e.ticket_id
WHERE e.event_type = 'sla_breached'
  AND e.created_at > now() - interval '7 days'
GROUP BY t.priority
ORDER BY count(*) DESC;

-- Breaches by intent: a recurring problem, not a staffing problem
SELECT t.current_intent, count(*)
FROM ticket_events e
JOIN tickets t ON t.id = e.ticket_id
WHERE e.event_type = 'sla_breached'
  AND e.created_at > now() - interval '7 days'
GROUP BY t.current_intent
ORDER BY count(*) DESC
LIMIT 10;
```

## Interpreting the result

- **Concentrated in one intent** → a product problem. A wave of
  `card_arrival` breaches is a card-issuing backlog, not an agent shortage. The
  "top intents" chart and the query above are what the spec's "recurring customer
  problems" requirement actually delivers.
- **Concentrated in one priority** → the policy may be wrong. If urgent is
  consistently missed by a wide margin, the one-hour window may not be achievable
  with current coverage. Changing it is a migration or a direct `sla_policies`
  update — it is reference data, not something the API exposes.
- **Uniform across everything** → staffing or a stalled queue. Check
  `worker-backlog.md`: if tickets are not being classified, they sit in `new`
  and the clock keeps running.
- **Concentrated in one agent's queue** → look at
  `assignments` for that agent and the open count per assignee.

## Immediate mitigation

1. Reassign urgent at-risk tickets to whoever is available:
   ```bash
   curl -X POST -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     localhost:8000/api/v1/tickets/$TICKET/assign -d '{"agent_id":"'$AGENT'"}'
   ```
2. Raise the priority of tickets the model under-ranked — `PATCH` with
   `{"priority": "urgent"}`; the deadline recomputes from the ticket's creation
   time under the new policy.
3. If the model is systematically under-ranking a recurring pattern, that is a
   feedback signal. Record corrections through `/feedback` rather than editing
   priorities ad hoc: the corrections are the dataset the next model is trained
   on, and ad-hoc edits are not.

## Do not

- **Do not** edit `sla_deadline` directly to make a breach disappear. It is the
  customer-facing commitment and the audit trail is built on it.
- **Do not** close tickets to clear the queue. `met_tickets` and
  `compliance_rate` are computed from `resolved_at` versus the deadline, so
  closing late still counts as a breach — the metric will not be gamed, only the
  customer will be.
