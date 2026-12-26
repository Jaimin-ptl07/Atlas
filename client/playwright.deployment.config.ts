import { defineConfig } from "@playwright/test";

/** A production installation. Run by scripts/deployment-test.sh. */
export default defineConfig({
  testDir: "e2e-deployment",
  outputDir: "test-results",
  use: {
    baseURL: process.env.ATLAS_URL,
    channel: "chrome",
    ignoreHTTPSErrors: true, // on localhost, Caddy signs its own certificate
    trace: "retain-on-failure",
  },
});
