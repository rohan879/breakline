import { defineConfig } from "@playwright/test";

const PORT = 4173;
const BASE_URL = `http://127.0.0.1:${PORT}`;
// System Chrome keeps the smoke test free of a browser download. On hosts
// where Chrome is not at Playwright's default path (e.g. NixOS), point
// PLAYWRIGHT_CHROME_PATH at the binary.
const chromePath = process.env.PLAYWRIGHT_CHROME_PATH;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    baseURL: BASE_URL,
    ...(chromePath
      ? { launchOptions: { executablePath: chromePath } }
      : { channel: "chrome" }),
    trace: "retain-on-failure",
  },
  webServer: {
    command: `npm run build:replay && node e2e/stage-replay.mjs && npm run preview:replay -- --host 127.0.0.1 --port ${PORT} --strictPort`,
    url: BASE_URL,
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
});
