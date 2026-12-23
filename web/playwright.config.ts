import { defineConfig, devices } from "@playwright/test";

const url = "http://localhost:3100";
// CI has already built the app in an earlier step, so it only starts it.
const build = process.env.A11Y_SKIP_BUILD ? "" : "npm run build && ";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // A flaky case must show up as a failure.
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: url, serviceWorkers: "block", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `${build}npm run start -- -p 3100`,
    url,
    // Never test whatever happens to be listening already: it may be other code.
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
