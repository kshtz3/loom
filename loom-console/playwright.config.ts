import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: process.env.LOOM_E2E_URL || "http://127.0.0.1:7062",
    headless: true,
    viewport: { width: 1440, height: 900 },
  },
});
