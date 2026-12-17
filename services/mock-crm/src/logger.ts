/**
 * Structured logging.
 *
 * One JSON object per line, because these lines end up in CloudWatch where
 * fields can be filtered and counted. A human-readable banner inside a JSON
 * envelope is useless to a log query, so `message` is a stable short phrase and
 * the interesting values are their own fields.
 */

export type LogLevel = "debug" | "info" | "warn" | "error";

export type LogFields = Record<string, unknown>;

const SERVICE = "opsbridge-mock-crm";

// Our own output would be drowned by an application logging every delivery at
// info in production; warning is the default floor. Tests default to error so a
// passing run stays readable.
const DEFAULT_LEVEL: LogLevel = process.env.NODE_ENV === "test" ? "error" : "info";
const MIN_LEVEL: LogLevel = (process.env.LOG_LEVEL as LogLevel) ?? DEFAULT_LEVEL;
const ORDER: Record<LogLevel, number> = { debug: 10, info: 20, warn: 30, error: 40 };

function emit(level: LogLevel, message: string, fields: LogFields = {}): void {
  if (ORDER[level] < ORDER[MIN_LEVEL]) {
    return;
  }

  // Date.now() rather than a formatted string: the consumer formats, and ISO
  // strings sort correctly only if everyone agrees on the timezone.
  const record = {
    timestamp: new Date().toISOString(),
    level,
    service: SERVICE,
    message,
    ...fields,
  };

  const line = JSON.stringify(record);
  if (level === "error") {
    process.stderr.write(`${line}\n`);
  } else {
    process.stdout.write(`${line}\n`);
  }
}

export const logger = {
  debug: (message: string, fields?: LogFields) => emit("debug", message, fields),
  info: (message: string, fields?: LogFields) => emit("info", message, fields),
  warn: (message: string, fields?: LogFields) => emit("warn", message, fields),
  error: (message: string, fields?: LogFields) => emit("error", message, fields),
};
