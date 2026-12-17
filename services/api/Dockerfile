# OpsBridge API image.
# Build context is the repository root so the shared classifier can be copied in:
#   docker build -f services/api/Dockerfile .

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app

WORKDIR /app

# curl is required by the container healthcheck; libpq is pulled in by psycopg[binary]
# but gcc/libpq-dev are deliberately not installed — the binary wheel is sufficient.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first so code changes do not invalidate the wheel layer.
COPY services/api/requirements.txt /tmp/requirements.txt
COPY services/api/requirements-dev.txt /tmp/requirements-dev.txt
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt

# The classifier lives in the worker tree but the API needs it for CLASSIFY_INLINE.
# Copying it here keeps one source of truth on disk.
COPY services/worker/classifier /app/classifier

COPY services/api/app /app/app
COPY services/api/alembic /app/alembic
COPY services/api/alembic.ini /app/alembic.ini
COPY services/api/scripts /app/scripts
COPY services/api/tests /app/tests
COPY services/api/pyproject.toml /app/pyproject.toml
COPY services/api/docker-entrypoint.sh /app/docker-entrypoint.sh

RUN chmod +x /app/docker-entrypoint.sh \
    && useradd --create-home --uid 10001 opsbridge \
    && mkdir -p /app/.storage \
    && chown -R opsbridge:opsbridge /app

USER opsbridge

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
