/**
 * Runtime configuration, read once at startup.
 *
 * Fault rates default to values that make the interesting behaviour visible in
 * a short demo without turning the stream into noise. They are deliberately
 * configurable rather than hardcoded so a test can pin them to 0 or 1.
 */
export interface MockCrmConfig {
  apiBaseUrl: string;
  hmacSecret: string;
  duplicateRate: number;
  failureRate: number;
  requestTimeoutMs: number;
  port: number;
  maxAttempts: number;
}

function readRate(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === "") {
    return fallback;
  }

  const parsed = Number(raw);
  if (Number.isNaN(parsed) || parsed < 0 || parsed > 1) {
    throw new Error(`${name} must be a probability between 0 and 1, got "${raw}"`);
  }
  return parsed;
}

function readInt(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === "") {
    return fallback;
  }
  const parsed = Number.parseInt(raw, 10);
  if (Number.isNaN(parsed) || parsed <= 0) {
    throw new Error(`${name} must be a positive integer, got "${raw}"`);
  }
  return parsed;
}

export function loadConfig(): MockCrmConfig {
  const hmacSecret = process.env.WEBHOOK_HMAC_SECRET;
  if (!hmacSecret) {
    throw new Error(
      "WEBHOOK_HMAC_SECRET must be set; it has to match the value the API verifies with.",
    );
  }

  return {
    apiBaseUrl: (process.env.CRM_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, ""),
    hmacSecret,
    duplicateRate: readRate("CRM_DUPLICATE_RATE", 0.15),
    failureRate: readRate("CRM_FAILURE_RATE", 0.1),
    requestTimeoutMs: readInt("CRM_REQUEST_TIMEOUT_MS", 5000),
    port: readInt("CRM_PORT", 3001),
    maxAttempts: readInt("CRM_MAX_ATTEMPTS", 4),
  };
}
