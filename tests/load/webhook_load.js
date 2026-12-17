/**
 * Load profile for the two endpoints that carry the most traffic.
 *
 * Not run in CI — it needs a running stack and produces noisy numbers on shared
 * runners. Run it deliberately:
 *
 *   k6 run tests/load/webhook_load.js \
 *     -e BASE_URL=http://localhost:8000 \
 *     -e EMAIL=supervisor@opsbridge.dev \
 *     -e PASSWORD=SupervisorLocal123! \
 *     -e WEBHOOK_SECRET=change-me-webhook-hmac-secret
 *
 * The webhook scenario deliberately reuses each event id twice, so the run also
 * measures the cost of the idempotency path rather than only the happy path.
 */

import crypto from "k6/crypto";
import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Trend } from "k6/metrics";

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";
const EMAIL = __ENV.EMAIL || "supervisor@opsbridge.dev";
const PASSWORD = __ENV.PASSWORD || "SupervisorLocal123!";
const WEBHOOK_SECRET = __ENV.WEBHOOK_SECRET || "change-me-webhook-hmac-secret";

const duplicateResponses = new Counter("webhook_duplicate_responses");
const ticketListLatency = new Trend("ticket_list_latency", true);

export const options = {
  scenarios: {
    browse: {
      executor: "ramping-vus",
      exec: "browse",
      startVUs: 1,
      stages: [
        { duration: "20s", target: 10 },
        { duration: "40s", target: 10 },
        { duration: "10s", target: 0 },
      ],
      gracefulRampDown: "10s",
    },
    ingest: {
      executor: "constant-arrival-rate",
      exec: "ingest",
      rate: 20,
      timeUnit: "1s",
      duration: "60s",
      preAllocatedVUs: 10,
      maxVUs: 40,
      startTime: "10s",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.05"],
    "http_req_duration{scenario:browse}": ["p(95)<500"],
    "http_req_duration{scenario:ingest}": ["p(95)<800"],
  },
};

export function setup() {
  const response = http.post(
    `${BASE_URL}/api/v1/auth/login/json`,
    JSON.stringify({ email: EMAIL, password: PASSWORD }),
    { headers: { "Content-Type": "application/json" } },
  );

  check(response, { "login succeeded": (r) => r.status === 200 });
  return { token: response.json("access_token") };
}

export function browse(data) {
  const headers = { Authorization: `Bearer ${data.token}` };

  const list = http.get(`${BASE_URL}/api/v1/tickets?limit=25&sort=-created_at`, {
    headers,
    tags: { name: "GET /api/v1/tickets" },
  });
  ticketListLatency.add(list.timings.duration);

  check(list, {
    "list returned 200": (r) => r.status === 200,
    "list has a total": (r) => typeof r.json("total") === "number",
  });

  const summary = http.get(`${BASE_URL}/api/v1/analytics/summary`, {
    headers,
    tags: { name: "GET /api/v1/analytics/summary" },
  });
  check(summary, { "summary returned 200": (r) => r.status === 200 });

  sleep(1);
}

export function ingest() {
  const eventId = `load-${__VU}-${__ITER}`;
  const body = JSON.stringify({
    event_id: eventId,
    event_type: "ticket.created",
    ticket: {
      customer_id: `load-cust-${__VU}`,
      subject: "Load test ticket",
      description: "My card payment was declined at the till this morning.",
      external_ref: `load-ref-${eventId}`,
    },
  });

  const timestamp = Math.floor(Date.now() / 1000);
  const signature = crypto.hmac("sha256", WEBHOOK_SECRET, `${timestamp}.${body}`, "hex");

  const headers = {
    "Content-Type": "application/json",
    "X-OpsBridge-Signature": `t=${timestamp},v1=${signature}`,
  };

  const response = http.post(`${BASE_URL}/api/v1/webhooks/crm`, body, {
    headers,
    tags: { name: "POST /api/v1/webhooks/crm" },
  });

  check(response, {
    "webhook accepted": (r) => r.status === 200,
  });

  // Redeliver the same event: this must be cheap and must not create a ticket.
  const redelivery = http.post(`${BASE_URL}/api/v1/webhooks/crm`, body, {
    headers,
    tags: { name: "POST /api/v1/webhooks/crm (duplicate)" },
  });

  if (redelivery.status === 200 && redelivery.json("duplicate") === true) {
    duplicateResponses.add(1);
  }
  check(redelivery, {
    "redelivery is reported as a duplicate": (r) => r.status === 200 && r.json("duplicate") === true,
  });
}
