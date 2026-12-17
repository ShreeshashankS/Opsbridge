/**
 * HMAC-SHA256 request signing.
 *
 * Mirrors `services/api/app/integrations/signing.py`. The signed message is
 * `${timestamp}.${rawBody}`, hex-encoded, carried in:
 *
 *   X-OpsBridge-Signature: t=<unix>,v1=<hex>
 *
 * The timestamp is inside the signature so a captured request cannot be
 * replayed once it falls outside the API's skew window.
 */
import { createHmac, timingSafeEqual } from "node:crypto";

export const SIGNATURE_HEADER = "X-OpsBridge-Signature";

export function computeSignature(
  secret: string,
  timestamp: number,
  rawBody: string,
): string {
  return createHmac("sha256", secret)
    .update(`${timestamp}.`)
    .update(rawBody, "utf8")
    .digest("hex");
}

export function buildSignatureHeader(
  secret: string,
  rawBody: string,
  timestamp: number = Math.floor(Date.now() / 1000),
): string {
  const signature = computeSignature(secret, timestamp, rawBody);
  return `t=${timestamp},v1=${signature}`;
}

export interface ParsedSignature {
  timestamp: number;
  signature: string;
}

export function parseSignatureHeader(header: string): ParsedSignature {
  const parts = new Map<string, string>();
  for (const chunk of header.split(",")) {
    const separator = chunk.indexOf("=");
    if (separator === -1) {
      continue;
    }
    parts.set(chunk.slice(0, separator).trim(), chunk.slice(separator + 1).trim());
  }

  const rawTimestamp = parts.get("t");
  const signature = parts.get("v1");
  if (!rawTimestamp || !signature) {
    throw new Error("Signature header is missing the timestamp or signature");
  }

  const timestamp = Number.parseInt(rawTimestamp, 10);
  if (Number.isNaN(timestamp)) {
    throw new Error("Signature timestamp is not an integer");
  }

  return { timestamp, signature };
}

export function verifySignature(options: {
  secret: string;
  header: string;
  rawBody: string;
  maxSkewSeconds?: number;
  now?: number;
}): boolean {
  const { secret, header, rawBody, maxSkewSeconds = 300 } = options;
  const now = options.now ?? Math.floor(Date.now() / 1000);

  let parsed: ParsedSignature;
  try {
    parsed = parseSignatureHeader(header);
  } catch {
    return false;
  }

  if (Math.abs(now - parsed.timestamp) > maxSkewSeconds) {
    return false;
  }

  const expected = computeSignature(secret, parsed.timestamp, rawBody);
  const expectedBuffer = Buffer.from(expected, "utf8");
  const providedBuffer = Buffer.from(parsed.signature, "utf8");

  if (expectedBuffer.length !== providedBuffer.length) {
    return false;
  }
  return timingSafeEqual(expectedBuffer, providedBuffer);
}
