import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The log format is a contract with CloudWatch metric filters, so it is worth
 * asserting rather than eyeballing.
 */
describe("logger", () => {
  const writes: string[] = [];

  beforeEach(() => {
    writes.length = 0;
    vi.spyOn(process.stdout, "write").mockImplementation((chunk: unknown) => {
      writes.push(String(chunk));
      return true;
    });
    vi.spyOn(process.stderr, "write").mockImplementation((chunk: unknown) => {
      writes.push(String(chunk));
      return true;
    });
    // The logger reads the level at import time, so force it for this module.
    process.env.LOG_LEVEL = "debug";
    vi.resetModules();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    delete process.env.LOG_LEVEL;
  });

  it("emits one JSON object per line with the expected fields", async () => {
    const { logger } = await import("../src/logger");

    logger.info("ticket delivered", { request_id: "req-1", attempts: 2 });

    expect(writes).toHaveLength(1);
    const record = JSON.parse(writes[0]!) as Record<string, unknown>;

    expect(record["level"]).toBe("info");
    expect(record["service"]).toBe("opsbridge-mock-crm");
    expect(record["message"]).toBe("ticket delivered");
    expect(record["request_id"]).toBe("req-1");
    expect(record["attempts"]).toBe(2);
    expect(typeof record["timestamp"]).toBe("string");
  });

  it("sends errors to stderr", async () => {
    const { logger } = await import("../src/logger");
    const stderr = vi.spyOn(process.stderr, "write");

    logger.error("delivery gave up", { event_id: "evt-1" });

    expect(stderr).toHaveBeenCalledTimes(1);
    const record = JSON.parse(String(stderr.mock.calls[0]![0])) as Record<string, unknown>;
    expect(record["level"]).toBe("error");
  });

  it("drops records below the configured level", async () => {
    process.env.LOG_LEVEL = "warn";
    const { logger } = await import("../src/logger");

    logger.debug("should not appear");
    logger.info("should not appear either");
    logger.warn("should appear");

    expect(writes).toHaveLength(1);
  });
});
