# Runbook: worker backlog

## Symptoms

- Tickets accumulate in `new` with no prediction.
- Dashboard "Awaiting human review" is flat while "Open tickets" rises.
- `/health` reports `"redis": "ok"` but `"model": "missing"`, or the queue depth
  keeps climbing.

## Measure first

```bash
# Queue depth
docker compose -f docker/compose.yaml exec -T redis redis-cli LLEN rq:queue:opsbridge

# Failed jobs, oldest first
docker compose -f docker/compose.yaml exec -T redis \
  redis-cli KEYS 'rq:job:*' | head -50

# Unclassified tickets
docker compose -f docker/compose.yaml exec -T api python - <<'PY'
from sqlalchemy import func, select
from sqlmodel import Session
from app.db import get_engine
from app.models.ticket import Ticket
from app.models.enums import TicketStatus

with Session(get_engine()) as s:
    count = s.exec(
        select(func.count()).select_from(Ticket)
        .where(Ticket.status == TicketStatus.NEW.value)
    ).one()
    print(f"tickets in 'new': {count}")
PY
```

Also check the worker is alive and what it is saying:

```bash
docker compose -f docker/compose.yaml ps worker
docker compose -f docker/compose.yaml logs --tail=200 worker
```

## Common causes

### 1. Model artifact missing

Log line: `Model artifact not found at /ml/artifacts/model.joblib. Run 'make train' …`

```bash
make train
docker compose -f docker/compose.yaml restart worker
```

Tickets stay in `new` rather than receiving a fabricated prediction. That is
intentional — but it means a missing artifact is an outage of classification, not
a silent degradation.

### 2. Worker crashed or is not consuming

```bash
docker compose -f docker/compose.yaml restart worker
```

If it crash-loops, the log will end in a traceback. The usual candidates: a
malformed `REDIS_URL`, or an unreachable database from inside the container.

### 3. Redis unreachable from the API

Log line: `Could not enqueue classification for ticket …`.

Ticket creation still succeeds — that is by design — so the symptom is a growing
`new` backlog rather than failed requests. Check:

```bash
docker compose -f docker/compose.yaml exec -T api python -c \
  "from app.core.queue import ping_redis; print(ping_redis())"
```

### 4. Genuine volume spike

If the queue is draining but slower than it fills, add workers. Each worker is
independent; RQ gives each job to exactly one.

```bash
docker compose -f docker/compose.yaml up -d --scale worker=3
```

## Draining a backlog safely

Jobs are idempotent — `UNIQUE (ticket_id, model_version)` means re-running one
cannot create a second prediction. So re-enqueueing unclassified tickets is safe:

```bash
docker compose -f docker/compose.yaml exec -T api python - <<'PY'
from datetime import timedelta
from sqlmodel import Session, select
from app.db import get_engine
from app.models.ticket import Ticket
from app.models.enums import TicketStatus
from app.services.classification_service import enqueue_or_run

with Session(get_engine()) as s:
    tickets = s.exec(
        select(Ticket).where(Ticket.status == TicketStatus.NEW.value).limit(200)
    ).all()
    for ticket in tickets:
        enqueue_or_run(s, ticket.id, inline=False)
    print(f"re-enqueued {len(tickets)} tickets")
PY
```

## The SLA sweep

The sweep shares the worker container. If the worker is down, **no breach events
are recorded** — but SLA risk on the dashboard is still correct, because it is
computed from the clock at read time rather than from stored flags. Nothing is
lost; on restart the sweep backfills one `sla_breached` event per breached ticket
that does not already have one.
