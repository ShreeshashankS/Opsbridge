/**
 * HTTP surface of the simulator.
 *
 * These endpoints are for driving the demo, so they are permissive and
 * synchronous: a burst returns once every ticket has been handed to the API.
 */
import { randomUUID } from "node:crypto";

import express, { type Express, type Request, type Response } from "express";

import {
  createStats,
  defaultSleep,
  submitTicket,
  type DeliveryOutcome,
  type DeliveryStats,
  REQUEST_ID_HEADER,
} from "./client";
import type { MockCrmConfig } from "./config";
import { nextTicket, templateCount, type TicketTemplate } from "./corpus";
import { logger } from "./logger";

interface BurstRequest {
  count?: unknown;
  delay_ms?: unknown;
}

function readTicketFromBody(body: Record<string, unknown>): TicketTemplate | null {
  const description = body.description;
  const subject = body.subject;
  const customerId = body.customer_id;

  if (typeof description !== "string" || description.trim() === "") {
    return null;
  }

  return {
    customerId: typeof customerId === "string" && customerId ? customerId : "cust-manual",
    subject: typeof subject === "string" && subject ? subject : description.slice(0, 80),
    description,
  };
}

function summarise(outcomes: DeliveryOutcome[]) {
  const delivered = outcomes.filter((outcome) => outcome.status === "delivered");
  return {
    submitted: outcomes.length,
    delivered: delivered.length,
    failed: outcomes.length - delivered.length,
    duplicates: delivered.filter((outcome) => outcome.duplicate).length,
    tickets: delivered
      .map((outcome) => outcome.ticketId)
      .filter((id): id is string => typeof id === "string"),
    failures: outcomes
      .filter((outcome) => outcome.status === "failed")
      .map((outcome) => ({ event_id: outcome.eventId, error: outcome.error })),
  };
}

export function createApp(config: MockCrmConfig): Express {
  const app = express();
  const stats: DeliveryStats = createStats();

  app.use(express.json({ limit: "1mb" }));

  // Correlation id: reuse an inbound one so a caller can trace across
  // services, otherwise mint one. Set on the response so the caller can quote
  // it, and reused for every delivery this request triggers.
  app.use((request: Request, response: Response, next) => {
    const inbound = request.header(REQUEST_ID_HEADER);
    const requestId =
      inbound && inbound.length > 0 && inbound.length <= 128 ? inbound : randomUUID();

    response.locals.requestId = requestId;
    response.setHeader(REQUEST_ID_HEADER, requestId);

    const startedAt = Date.now();
    response.on("finish", () => {
      logger.info("request", {
        request_id: requestId,
        method: request.method,
        path: request.originalUrl,
        status: response.statusCode,
        duration_ms: Date.now() - startedAt,
      });
    });

    next();
  });

  app.get("/health", (_request: Request, response: Response) => {
    response.json({
      status: "ok",
      service: "opsbridge-mock-crm",
      target: config.apiBaseUrl,
      templates: templateCount(),
      fault_injection: {
        duplicate_rate: config.duplicateRate,
        failure_rate: config.failureRate,
      },
    });
  });

  app.get("/simulate/status", (_request: Request, response: Response) => {
    response.json({ stats, config: { ...config, hmacSecret: "[redacted]" } });
  });

  app.post("/simulate/submit", async (request: Request, response: Response) => {
    const body = (request.body ?? {}) as Record<string, unknown>;
    const ticket = readTicketFromBody(body) ?? nextTicket();

    const outcome = await submitTicket(config, ticket, {
      stats,
      requestId: response.locals["requestId"] as string,
    });

    response.status(outcome.status === "delivered" ? 201 : 502).json({
      ...outcome,
      ticket,
    });
  });

  app.post("/simulate/burst", async (request: Request, response: Response) => {
    const body = (request.body ?? {}) as BurstRequest;

    const rawCount = Number(body.count ?? 10);
    if (!Number.isFinite(rawCount) || rawCount < 1 || rawCount > 200) {
      response.status(422).json({ detail: "count must be an integer between 1 and 200" });
      return;
    }
    const count = Math.floor(rawCount);

    const delayMs = Number(body.delay_ms ?? 50);
    const pause = Number.isFinite(delayMs) && delayMs >= 0 ? delayMs : 50;

    const outcomes: DeliveryOutcome[] = [];
    for (let index = 0; index < count; index += 1) {
      outcomes.push(
        await submitTicket(config, nextTicket(), {
          stats,
          requestId: response.locals["requestId"] as string,
        }),
      );
      if (pause > 0 && index < count - 1) {
        await defaultSleep(pause);
      }
    }

    const summary = summarise(outcomes);
    logger.info("burst complete", {
      request_id: response.locals["requestId"],
      ...summary,
      tickets: undefined, // the id list is noise at this level
    });

    response.json(summary);
  });

  app.use((_request: Request, response: Response) => {
    response.status(404).json({ detail: "Not found" });
  });

  return app;
}
