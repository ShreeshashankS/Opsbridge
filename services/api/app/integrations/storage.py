"""Attachment storage.

Two backends behind one interface. Local disk is the default because the
Compose stack and the EC2 deployment both persist a volume; S3 is used when
`STORAGE_BACKEND=s3`, which is what the managed AWS deployment expects.

"Private" is a property of the design, not a hope:

- objects are keyed by `{ticket_id}/{random}` — never by user-supplied names, so
  a filename like `../../etc/passwd` cannot escape the prefix;
- the bucket is private and access is only ever through a signed URL or a stream
  proxied by the API, which has already checked that the caller may read the
  ticket;
- uploads are size- and type-limited before anything is written.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024

ALLOWED_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "application/pdf",
        "text/plain",
        "text/csv",
        "application/zip",
    }
)


class AttachmentRejected(ValueError):
    """The upload is not acceptable: too large, wrong type, or unusable name."""


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    size_bytes: int
    content_type: str


class StorageBackend(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str) -> StoredObject: ...

    def read(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def signed_url(self, key: str, *, expires_seconds: int = 300) -> str | None:
        """A time-limited URL, or None when the API should stream the bytes."""
        ...


def validate_upload(filename: str, content_type: str, size: int) -> None:
    """Reject bad uploads before any bytes are stored."""
    if size <= 0:
        raise AttachmentRejected("The file is empty")
    if size > MAX_ATTACHMENT_BYTES:
        raise AttachmentRejected(
            f"The file is larger than the {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB limit"
        )
    if content_type not in ALLOWED_CONTENT_TYPES:
        allowed = ", ".join(sorted(ALLOWED_CONTENT_TYPES))
        raise AttachmentRejected(
            f"Content type '{content_type}' is not allowed. Permitted: {allowed}"
        )
    if not filename or filename in {".", ".."}:
        raise AttachmentRejected("A filename is required")


def build_key(ticket_id: uuid.UUID, filename: str) -> str:
    """Build a storage key that cannot escape its prefix.

    The original name is kept only as a trailing extension for human
    legibility; the identifying part is a random token, so two uploads of the
    same filename never collide and nothing user-supplied becomes a path
    component.
    """
    suffix = Path(filename).suffix.lower()
    if len(suffix) > 10 or not suffix.replace(".", "").isalnum():
        suffix = ""
    return f"{ticket_id}/{uuid.uuid4().hex}{suffix}"


class LocalStorage:
    name = "local"

    def __init__(self, root: str) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        # Defence in depth: keys are generated, but a bad key must never write
        # outside the storage root.
        if not str(candidate).startswith(str(self.root)):
            raise AttachmentRejected("Resolved path escapes the storage root")
        return candidate

    def put(self, key: str, data: bytes, content_type: str) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return StoredObject(key=key, size_bytes=len(data), content_type=content_type)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        path.unlink(missing_ok=True)

    def signed_url(self, key: str, *, expires_seconds: int = 300) -> str | None:
        # No object storage to sign against; the API streams the file instead.
        return None


class S3Storage:
    name = "s3"

    def __init__(self, bucket: str, region: str) -> None:
        self.bucket = bucket
        self.region = region
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import boto3  # imported lazily: only deployments using S3 need it
        except ImportError as exc:  # pragma: no cover - depends on the image
            raise RuntimeError(
                "STORAGE_BACKEND=s3 requires boto3. Install it with "
                "`pip install boto3`, or set STORAGE_BACKEND=local."
            ) from exc

        self._client = boto3.client("s3", region_name=self.region)
        return self._client

    def put(self, key: str, data: bytes, content_type: str) -> StoredObject:
        client = self._get_client()
        client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            # Server-side encryption at rest, independent of bucket defaults.
            ServerSideEncryption="AES256",
        )
        return StoredObject(key=key, size_bytes=len(data), content_type=content_type)

    def read(self, key: str) -> bytes:
        client = self._get_client()
        response = client.get_object(Bucket=self.bucket, Key=key)
        return response["Body"].read()

    def delete(self, key: str) -> None:
        self._get_client().delete_object(Bucket=self.bucket, Key=key)

    def signed_url(self, key: str, *, expires_seconds: int = 300) -> str | None:
        client = self._get_client()
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_seconds,
        )


_backend: StorageBackend | None = None


def get_storage() -> StorageBackend:
    """The configured backend, constructed once per process."""
    global _backend
    if _backend is not None:
        return _backend

    if settings.storage_backend == "s3":
        _backend = S3Storage(settings.s3_bucket, settings.aws_region)
        logger.info("Attachment storage: s3://%s", settings.s3_bucket)
    else:
        _backend = LocalStorage(settings.storage_local_path)
        logger.info("Attachment storage: local at %s", settings.storage_local_path)

    return _backend


def reset_storage() -> None:
    """Drop the cached backend. Used by tests that change the configuration."""
    global _backend
    _backend = None
