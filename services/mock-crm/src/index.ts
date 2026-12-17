/**
 * Simulated external CRM.
 *
 * Stands in for the ticketing system of whatever CRM the fintech actually uses.
 * It is a separate process in a different language on purpose: it forces the
 * integration boundary to be a real HTTP contract with signatures, retries and
 * duplicate delivery, rather than a function call that could never fail.
 */
import { loadConfig } from "./config";
import { logger } from "./logger";
import { createApp } from "./routes";

function main(): void {
  const config = loadConfig();
  const app = createApp(config);

  app.listen(config.port, () => {
    logger.info("mock-crm listening", {
      port: config.port,
      target: config.apiBaseUrl,
      duplicate_rate: config.duplicateRate,
      failure_rate: config.failureRate,
      request_timeout_ms: config.requestTimeoutMs,
      log_format: "json",
    });
  });
}

main();
