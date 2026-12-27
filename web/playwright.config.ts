import { defineConfig } from "@playwright/test";

/** Browser tests against the real program with its simulated market. Build the page first: `npm run build`. */
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  workers: 4,
  reporter: [["list"]],
  use: {
    channel: "chrome",
    viewport: { width: 1512, height: 860 },
    timezoneId: "Europe/Stockholm",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
