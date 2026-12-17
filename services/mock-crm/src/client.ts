/**
 * Delivery client.
 *
 * Reproduces the behaviour of a real external system rather than a happy-path
 * curl: it retries with exponential backoff and jitter, gives up on permanent
 * failures, honours Retry-After, and occasionally delivers the same event twice.
 *
 * Every source of randomness is injected so tests can pin the behaviour instead
 * of hoping for a particular draw.
 */
import { randomUUID } from "node:crypto";

import type { MockCrmConfig } from "./config";
import type { TicketTemplate } from "./corpus";
import { logger } from "./logger";
import { buildSignatureHeader, SIGNATURE_HEADER } from "./signing";

export type RandomSource = () => number;

export const REQUEST_ID_HEADER = "X-Request-ID";

export interface DeliveryOutcome {
  eventId: string;
  externalRef: string;
  status: "delivered" | "failed";
  /** True when the API reported this delivery as a repeat of one it already had. */
  duplicate: boolean;
  /** True when this client sent the event more than once itself. */
  duplicateDeliveryAttempted: boolean;
  attempts: number;
  ticketId?: string;
  error?: string;
}

export interface DeliveryStats {
  submitted: number;
  delivered: number;
  duplicates: number;
  retries: number;
  failures: number;
}

export function createStats(): DeliveryStats {
  return { submitted: 0, delivered: 0, duplicates: 0, retries: 0, failures: 0 };
}

export function defaultSleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Exponential backoff with full jitter: 0..base * 2^attempt. */
export function backoffDelay(attempt: number, random: RandomSource = Math.random): number {
  const ceiling = Math.min(200 * 2 ** attempt, 5000);
  return Math.floor(random() * ceiling);
}

interface SendResult {
  ok: boolean;
  retryable: boolean;
  status: number;
  body: Record<string, unknown> | null;
  error?: string;
  retryAfterMs?: number;
}

async function sendOnce(
  config: MockCrmConfig,
  rawBody: string,
  requestId?: string,
): Promise<SendResult> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), config.requestTimeoutMs);

  try {
    const response = await fetch(`${config.apiBaseUrl}/api/v1/webhooks/crm`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        ...(requestId ? { [REQUEST_ID_HEADER]: requestId } : {}),
        [SIGNATURE_HEADER]: buildSignatureHeader(config.hmacSecret, rawBody),
      },
      body: rawBody,
      signal: controller.signal,
    });

    const text = await response.text();
    let body: Record<string, unknown> | null = null;
    try {
      body = text ? (JSON.parse(text) as Record<string, unknown>) : null;
    } catch {
      body = { raw: text };
    }

    const retryAfter = response.headers.get("retry-after");
    return {
      ok: response.ok,
      // 429 and 5xx are worth another attempt; 4xx means the request itself is wrong.
      retryable: response.status === 429 || response.status >= 500,
      status: response.status,
      body,
      retryAfterMs: retryAfter ? Number.parseInt(retryAfter, 10) * 1000 : undefined,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { ok: false, retryable: true, status: 0, body: null, error: message };
  } finally {
    clearTimeout(timeout);
  }
}

/**
 * Submit one ticket to the API.
 *
 * `eventId` is generated once and reused across retries and the deliberate
 * duplicate, which is exactly what makes the API's idempotency testable.
 */
export async function submitTicket(
  config: MockCrmConfig,
  ticket: TicketTemplate,
  options: {
    random?: RandomSource;
    sleep?: (ms: number) => Promise<void>;
    stats?: DeliveryStats;
    requestId?: string;
  } = {},
): Promise<DeliveryOutcome> {
  const random = options.random ?? Math.random;
  const sleep = options.sleep ?? defaultSleep;
  const stats = options.stats;
  // The same correlation id is reused for retries and the deliberate duplicate:
  // they are one logical delivery, and the API logs will show it that way.
  const requestId = options.requestId ?? randomUUID();
  const startedAt = Date.now();

  const eventId = randomUUID();
  const externalRef = `crm-${eventId}`;

  const payload = JSON.stringify({
    event_id: eventId,
    event_type: "ticket.created",
    occurred_at: new Date().toISOString(),
    ticket: {
      customer_id: ticket.customerId,
      subject: ticket.subject,
      description: ticket.description,
      external_ref: externalRef,
    },
  });

  if (stats) stats.submitted += 1;

  let attempts = 0;
  let lastError: string | undefined;
  let delivered: SendResult | null = null;

  while (attempts < config.maxAttempts) {
    attempts += 1;

    // Simulated transport failure: the request never reaches the API.
    if (random() < config.failureRate) {
      lastError = "simulated transport failure";
      if (stats) stats.retries += 1;
      logger.warn("Delivery attempt failed before reaching the API", {
        request_id: requestId,
        event_id: eventId,
        attempt: attempts,
        reason: "simulated_transport_failure",
      });
      await sleep(backoffDelay(attempts - 1, random));
      continue;
    }

    const result = await sendOnce(config, payload, requestId);

    if (result.ok) {
      delivered = result;
      break;
    }

    lastError = result.error ?? `HTTP ${result.status}`;
    if (!result.retryable) {
      logger.warn("API rejected the delivery", {
        request_id: requestId,
        event_id: eventId,
        attempt: attempts,
        status: result.status,
      });
      break;
    }

    if (stats) stats.retries += 1;
    logger.warn("Delivery attempt failed, retrying", {
      request_id: requestId,
      event_id: eventId,
      attempt: attempts,
      status: result.status,
      error: lastError,
      backoff_ms: result.retryAfterMs ?? backoffDelay(attempts - 1, random),
    });
    await sleep(result.retryAfterMs ?? backoffDelay(attempts - 1, random));
  }

  if (!delivered) {
    if (stats) stats.failures += 1;
    logger.error("Delivery gave up", {
      request_id: requestId,
      event_id: eventId,
      attempts,
      error: lastError,
      duration_ms: Date.now() - startedAt,
    });
    return {
      eventId,
      externalRef,
      status: "failed",
      duplicate: false,
      duplicateDeliveryAttempted: false,
      attempts,
      error: lastError,
    };
  }

  if (stats) stats.delivered += 1;

  let duplicate = delivered.body?.duplicate === true;
  let duplicateDeliveryAttempted = false;

  // Deliver the same event a second time. This is the behaviour the API's
  // deduplication has to survive.
  if (random() < config.duplicateRate) {
    duplicateDeliveryAttempted = true;
    const second = await sendOnce(config, payload, requestId);
    if (second.ok && second.body?.duplicate === true) {
      duplicate = true;
      if (stats) stats.duplicates += 1;
      logger.info("Redelivery correctly absorbed as a duplicate", {
        request_id: requestId,
        event_id: eventId,
        ticket_id: second.body?.ticket_id,
      });
    } else {
      // If this fires, the API created a second ticket for the same event id,
      // which is the one bug this simulator exists to catch.
      logger.error("Redelivery was NOT recognised as a duplicate", {
        request_id: requestId,
        event_id: eventId,
        status: second.status,
        body: second.body,
      });
    }
  }

  const outcome: DeliveryOutcome = {
    eventId,
    externalRef,
    status: "delivered",
    duplicate,
    duplicateDeliveryAttempted,
    attempts,
    ticketId:
      typeof delivered.body?.ticket_id === "string" ? delivered.body.ticket_id : undefined,
  };

  logger.info("Ticket delivered", {
    request_id: requestId,
    event_id: eventId,
    ticket_id: outcome.ticketId,
    attempts,
    duplicate,
    duration_ms: Date.now() - startedAt,
  });

  return outcome;
}
