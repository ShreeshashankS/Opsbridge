"""HMAC signing for inbound and outbound CRM webhooks.

The scheme is Stripe-style: the signature covers a timestamp and the raw
request body, so a captured payload cannot be replayed after the skew window
and cannot be edited without invalidating the signature.

Header format:

    X-OpsBridge-Signature: t=1700000000,v1=<hex-encoded hmac-sha256>

where the signed message is ``f"{timestamp}.{raw_body}"``.
"""

from __future__ import annotations

import hashlib
import hmac
import time

HEADER_NAME = "X-OpsBridge-Signature"


class SignatureError(ValueError):
    """The signature is missing, malformed, stale or does not match."""


def compute_signature(secret: str, timestamp: int, raw_body: bytes) -> str:
    message = f"{timestamp}.".encode() + raw_body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def build_header(secret: str, raw_body: bytes, *, timestamp: int | None = None) -> str:
    """Produce a header value for an outbound request."""
    ts = int(timestamp if timestamp is not None else time.time())
    return f"t={ts},v1={compute_signature(secret, ts, raw_body)}"


def _parse_header(header: str) -> tuple[int, str]:
    parts: dict[str, str] = {}
    for chunk in header.split(","):
        if "=" not in chunk:
            continue
        key, _, value = chunk.partition("=")
        parts[key.strip()] = value.strip()

    if "t" not in parts or "v1" not in parts:
        raise SignatureError("Signature header is missing the timestamp or signature")

    try:
        timestamp = int(parts["t"])
    except ValueError as exc:
        raise SignatureError("Signature timestamp is not an integer") from exc

    return timestamp, parts["v1"]


def verify_signature(
    *,
    secret: str,
    header: str | None,
    raw_body: bytes,
    max_skew_seconds: int,
    now: int | None = None,
) -> None:
    """Raise SignatureError unless the header authenticates this exact body."""
    if not header:
        raise SignatureError("Missing X-OpsBridge-Signature header")

    timestamp, provided = _parse_header(header)

    current = int(now if now is not None else time.time())
    if abs(current - timestamp) > max_skew_seconds:
        raise SignatureError(
            f"Signature timestamp is outside the allowed {max_skew_seconds}s window"
        )

    expected = compute_signature(secret, timestamp, raw_body)
    # Constant-time comparison: a byte-by-byte early exit leaks the prefix.
    if not hmac.compare_digest(expected, provided):
        raise SignatureError("Signature does not match the request body")
