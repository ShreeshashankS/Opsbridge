# Runbook: database unavailable

## Symptoms

- `/health` returns `503` with `"database": "unavailable"`.
- API requests fail with `500`; the load balancer removes the task from the
  target group.
- Worker logs `OperationalError` and RQ jobs fail after repeated retries.

## Immediate checks

```bash
docker compose -f docker/compose.yaml ps db
docker compose -f docker/compose.yaml logs --tail=100 db
docker compose -f docker/compose.yaml exec -T db pg_isready -U opsbridge -d opsbridge
```

In AWS:

```bash
aws rds describe-db-instances --db-instance-identifier opsbridge-staging-postgres \
  --query 'DBInstances[0].DBInstanceStatus'
```

Common statuses: `available`, `storage-full`, `rebooting`, `backing-up`,
`incompatible-network`.

## What still works while the database is down

Nothing that reads or writes tickets. The API returns 503; the web UI shows
errors. This is a total outage, not a degraded one.

## Recovery

1. **Transient / restarted instance.** Wait for the healthcheck. The API's
   engine uses `pool_pre_ping`, so stale connections are discarded automatically
   rather than serving errors after the database returns.
2. **Storage full.** Increase `allocated_storage` (gp3 allows online growth):
   ```bash
   aws rds modify-db-instance --db-instance-identifier opsbridge-staging-postgres \
     --allocated-storage 50 --apply-immediately
   ```
   Then find what filled it — usually `ticket_events` if something is writing
   events in a loop.
3. **Restore from a snapshot.** `terraform apply` after changing
   `final_snapshot_identifier`, or use the console. Restoring creates a *new*
   instance; update the SSM `database-url` parameter and redeploy the API and
   worker so they pick it up.

## After recovery

- Check for a ticket backlog: the worker will drain the queue. If Redis was also
  affected, jobs may have been lost — see `worker-backlog.md`.
- Verify the SLA sweep has resumed: the worker logs `SLA sweep recorded N new
  breach(es)` every `SLA_SWEEP_INTERVAL_SECONDS`.
- Confirm `integration_events` has no rows stuck in `received`. A row stuck there
  means a delivery was recorded but never processed:
  ```sql
  SELECT id, external_event_id, received_at
  FROM integration_events
  WHERE status = 'received' AND received_at < now() - interval '10 minutes';
  ```
  Redelivering the event from the producer is safe: a `received` row is treated
  as "already seen", so if you want it reprocessed, set it to `failed` first.

## Prevention

- The `api_5xx` CloudWatch alarm fires on the symptom.
- `backup_retention_period` is 7 days; verify with
  `aws rds describe-db-instances --query 'DBInstances[0].BackupRetentionPeriod'`.
- `deletion_protection = true` is set on the RDS instance.
