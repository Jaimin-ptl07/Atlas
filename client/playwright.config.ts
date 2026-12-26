import { defineConfig } from "@playwright/test";

const port = 13000;

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  fullyParallel: true,
  workers: 3,
  forbidOnly: Boolean(process.env.CI),
  use: { baseURL: `http://localhost:${port}`, channel: "chrome", trace: "retain-on-failure" },
  webServer: {
    command: "npm start",
    url: `http://localhost:${port}/sign-in`,
    env: { PORT: String(port), ATLAS_API_URL: process.env.ATLAS_TEST_ENDPOINT ?? "" },
  },
});
