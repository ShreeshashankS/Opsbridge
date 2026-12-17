# OpsBridge worker image.
# Build context is the repository root so the API's domain code can be reused:
#   docker build -f services/worker/Dockerfile .

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app:/app/worker

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY services/api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# The worker writes predictions through the same models and services the API
# uses. Sharing the package is what keeps the two from drifting apart.
COPY services/api/app /app/app
COPY services/worker /app/worker

RUN useradd --create-home --uid 10001 opsbridge \
    && chown -R opsbridge:opsbridge /app

USER opsbridge

CMD ["python", "-m", "worker.main"]
