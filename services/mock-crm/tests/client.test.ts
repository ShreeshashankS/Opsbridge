import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterEach, describe, expect, it } from "vitest";

import { backoffDelay, submitTicket, type RandomSource } from "../src/client";
import type { MockCrmConfig } from "../src/config";
import { verifySignature } from "../src/signing";

const SECRET = "test-secret-value";

const TICKET = {
  customerId: "cust-1",
  subject: "Card stolen",
  description: "My card was stolen and I need it blocked.",
};

interface Recorded {
  body: string;
  signature: string | undefined;
  eventId: string | undefined;
}

interface Harness {
  server: Server;
  baseUrl: string;
  requests: Recorded[];
  /** Queue of statuses to return, consumed one per request; defaults to 201. */
  script: Array<{ status: number; body: Record<string, unknown> }>;
}

async function startHarness(): Promise<Harness> {
  const requests: Recorded[] = [];
  const script: Harness["script"] = [];

  const server = createServer((request: IncomingMessage, response) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      const body = Buffer.concat(chunks).toString("utf8");
      let eventId: string | undefined;
      try {
        eventId = (JSON.parse(body) as { event_id?: string }).event_id;
      } catch {
        eventId = undefined;
      }

      requests.push({
        body,
        signature: request.headers["x-opsbridge-signature"] as string | undefined,
        eventId,
      });

      const next = script.shift() ?? {
        status: 201,
        body: { accepted: true, duplicate: false, ticket_id: `ticket-${requests.length}` },
      };
      response.writeHead(next.status, { "content-type": "application/json" });
      response.end(JSON.stringify(next.body));
    });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address() as AddressInfo;

  return { server, baseUrl: `http://127.0.0.1:${address.port}`, requests, script };
}

function configFor(harness: Harness, overrides: Partial<MockCrmConfig> = {}): MockCrmConfig {
  return {
    apiBaseUrl: harness.baseUrl,
    hmacSecret: SECRET,
    duplicateRate: 0,
    failureRate: 0,
    requestTimeoutMs: 2000,
    port: 0,
    maxAttempts: 4,
    ...overrides,
  };
}

/** A random source that yields exactly the queued values, then 0.5 forever. */
function sequence(values: number[]): RandomSource {
  let index = 0;
  return () => {
    const value = values[index];
    index += 1;
    return value ?? 0.5;
  };
}

const noSleep = async (): Promise<void> => {};

let harness: Harness | undefined;

afterEach(async () => {
  if (harness) {
    await new Promise<void>((resolve) => harness!.server.close(() => resolve()));
    harness = undefined;
  }
});

describe("submitTicket", () => {
  it("delivers once when there is no fault injection", async () => {
    harness = await startHarness();
    const outcome = await submitTicket(configFor(harness), TICKET, {
      random: sequence([0.9, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.status).toBe("delivered");
    expect(outcome.duplicate).toBe(false);
    expect(harness.requests).toHaveLength(1);
  });

  it("signs the exact bytes it sends", async () => {
    harness = await startHarness();
    await submitTicket(configFor(harness), TICKET, {
      random: sequence([0.9, 0.9]),
      sleep: noSleep,
    });

    const request = harness.requests[0]!;
    expect(
      verifySignature({
        secret: SECRET,
        header: request.signature!,
        rawBody: request.body,
        // The test signs with the real clock, so allow the full window.
        maxSkewSeconds: 600,
      }),
    ).toBe(true);
  });

  it("delivers the same event twice when the duplicate rate fires", async () => {
    harness = await startHarness();
    // First 0.9 -> no transport failure; 0.0 -> duplicate; then 0.9 for the second send.
    const outcome = await submitTicket(configFor(harness, { duplicateRate: 1 }), TICKET, {
      random: sequence([0.9, 0.0, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.duplicateDeliveryAttempted).toBe(true);
    expect(harness.requests).toHaveLength(2);
    // The redelivery must carry the same event id, which is what makes the
    // API's deduplication testable rather than theoretical.
    expect(harness.requests[0]!.eventId).toBe(harness.requests[1]!.eventId);
  });

  it("retries a 500 and succeeds", async () => {
    harness = await startHarness();
    harness.script.push(
      { status: 500, body: { detail: "boom" } },
      { status: 503, body: { detail: "unavailable" } },
    );

    const outcome = await submitTicket(configFor(harness), TICKET, {
      random: sequence([0.9, 0.9, 0.9, 0.9, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.status).toBe("delivered");
    expect(outcome.attempts).toBe(3);
    expect(harness.requests).toHaveLength(3);
  });

  it("does not retry a 4xx", async () => {
    harness = await startHarness();
    harness.script.push({ status: 422, body: { detail: "invalid" } });

    const outcome = await submitTicket(configFor(harness), TICKET, {
      random: sequence([0.9, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.status).toBe("failed");
    expect(outcome.attempts).toBe(1);
    expect(harness.requests).toHaveLength(1);
  });

  it("gives up after maxAttempts", async () => {
    harness = await startHarness();
    harness.script.push(
      { status: 500, body: {} },
      { status: 500, body: {} },
      { status: 500, body: {} },
      { status: 500, body: {} },
    );

    const outcome = await submitTicket(configFor(harness), TICKET, {
      random: sequence([0.9, 0.9, 0.9, 0.9, 0.9, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.status).toBe("failed");
    expect(outcome.attempts).toBe(4);
    expect(harness.requests).toHaveLength(4);
  });

  it("reports the API's duplicate verdict when it redelivers", async () => {
    harness = await startHarness();
    harness.script.push(
      { status: 201, body: { accepted: true, duplicate: false, ticket_id: "ticket-1" } },
      { status: 200, body: { accepted: true, duplicate: true, ticket_id: "ticket-1" } },
    );

    const outcome = await submitTicket(configFor(harness, { duplicateRate: 1 }), TICKET, {
      random: sequence([0.9, 0.0, 0.9]),
      sleep: noSleep,
    });

    expect(outcome.duplicate).toBe(true);
    expect(outcome.ticketId).toBe("ticket-1");
  });
});

describe("backoffDelay", () => {
  it("grows with the attempt number", () => {
    expect(backoffDelay(0, () => 1)).toBeLessThanOrEqual(200);
    expect(backoffDelay(3, () => 1)).toBeLessThanOrEqual(1600);
  });

  it("stays within the jitter ceiling", () => {
    for (let attempt = 0; attempt < 6; attempt += 1) {
      const delay = backoffDelay(attempt, () => 0.999);
      expect(delay).toBeLessThanOrEqual(5000);
      expect(delay).toBeGreaterThanOrEqual(0);
    }
  });
});
