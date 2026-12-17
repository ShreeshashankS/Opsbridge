# Training image.
# Build context is the repository root:
#   docker compose -f docker/compose.yaml run --rm ml-train

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /ml

COPY ml/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# The text-cleaning function is shared with the worker so training and serving
# cannot drift apart. Copied rather than imported across trees: there is one
# source file, and this image gets a byte-identical copy of it.
COPY services/worker/classifier /ml/classifier

# The compose stack mounts the host ./ml directory over this, so edits to the
# training code take effect without a rebuild. The COPY keeps the image usable
# on its own.
COPY ml /ml

CMD ["python", "training/train.py"]
