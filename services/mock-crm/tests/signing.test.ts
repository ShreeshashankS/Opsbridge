import { describe, expect, it } from "vitest";

import {
  buildSignatureHeader,
  computeSignature,
  parseSignatureHeader,
  verifySignature,
} from "../src/signing";

const SECRET = "test-secret-value";
const BODY = JSON.stringify({ event_id: "evt-1", ticket: { subject: "Card lost" } });

describe("signature header", () => {
  it("verifies a header it produced itself", () => {
    const header = buildSignatureHeader(SECRET, BODY);
    expect(verifySignature({ secret: SECRET, header, rawBody: BODY })).toBe(true);
  });

  it("round-trips the timestamp and signature", () => {
    const header = buildSignatureHeader(SECRET, BODY, 1_700_000_000);
    const parsed = parseSignatureHeader(header);

    expect(parsed.timestamp).toBe(1_700_000_000);
    expect(parsed.signature).toBe(computeSignature(SECRET, 1_700_000_000, BODY));
  });

  it("rejects a body that changed after signing", () => {
    const header = buildSignatureHeader(SECRET, BODY);
    const tampered = BODY.replace("Card lost", "Card stolen");

    expect(verifySignature({ secret: SECRET, header, rawBody: tampered })).toBe(false);
  });

  it("rejects a signature produced with a different secret", () => {
    const header = buildSignatureHeader("another-secret", BODY);
    expect(verifySignature({ secret: SECRET, header, rawBody: BODY })).toBe(false);
  });

  it("rejects a stale timestamp outside the allowed window", () => {
    const now = 1_700_000_000;
    const header = buildSignatureHeader(SECRET, BODY, now - 900);

    expect(
      verifySignature({ secret: SECRET, header, rawBody: BODY, maxSkewSeconds: 300, now }),
    ).toBe(false);
  });

  it("accepts a timestamp inside the allowed window", () => {
    const now = 1_700_000_000;
    const header = buildSignatureHeader(SECRET, BODY, now - 30);

    expect(
      verifySignature({ secret: SECRET, header, rawBody: BODY, maxSkewSeconds: 300, now }),
    ).toBe(true);
  });

  it("reports a malformed header rather than throwing", () => {
    expect(() => parseSignatureHeader("nonsense")).toThrow(/missing/i);
    expect(verifySignature({ secret: SECRET, header: "nonsense", rawBody: BODY })).toBe(false);
  });
});
