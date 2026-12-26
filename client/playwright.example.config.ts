import { defineConfig } from "@playwright/test";

/** The reference application in Docker Compose. See examples/customer-support-agent. */
export default defineConfig({
  testDir: "e2e-example",
  outputDir: "test-results",
  timeout: 180_000,
  expect: { timeout: 60_000 }, // containers start, and lookups wait a few seconds
  use: {
    baseURL: `http://localhost:${process.env.CONSOLE_PORT ?? 3000}`,
    channel: "chrome",
    trace: "retain-on-failure",
  },
});
