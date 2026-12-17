import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["tests/**/*.test.ts"],
    environment: "node",
    // The client tests spin up loopback servers; a per-test timeout keeps a
    // hung socket from stalling the suite.
    testTimeout: 10_000,
  },
});
