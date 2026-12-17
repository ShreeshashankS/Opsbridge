#!/usr/bin/env bash
# Container entrypoint: wait for Postgres, apply migrations, then run the command.
#
# Migrations run here rather than in `make up` so that a plain `docker compose up`
# still produces a working database. Alembic is idempotent at head, so an explicit
# `make migrate` afterwards is a no-op.
set -euo pipefail

if [[ "${SKIP_MIGRATIONS:-false}" != "true" ]]; then
    echo "opsbridge: waiting for database..."
    python - <<'PY'
import sys
import time

from sqlalchemy import create_engine, text

from app.core.config import settings

deadline = time.monotonic() + 60
last_error: Exception | None = None

while time.monotonic() < deadline:
    try:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        print("opsbridge: database is reachable")
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001 - retry loop, error reported at the end
        last_error = exc
        time.sleep(1.0)

print(f"opsbridge: database did not become reachable within 60s: {last_error}", file=sys.stderr)
sys.exit(1)
PY

    echo "opsbridge: applying migrations..."
    alembic upgrade head
fi

exec "$@"
