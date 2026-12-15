import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  // Production verification is run explicitly (see e2e/prod.spec.ts).
  testIgnore: ["**/prod.spec.ts"],
  fullyParallel: true,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:5173",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "npm run dev",
    url: "http://localhost:5173",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
