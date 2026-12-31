import { existsSync } from "node:fs";

import { chromium, defineConfig, devices } from "@playwright/test";

import { browserTests } from "./worktree.ts";

// `make e2e` runs the browser tests on their own database and their own servers (Django, and the Vite dev
// server that proxies to it), so what a test makes up never shows in the app you open with `make dev`, and a
// `make dev` that is running is left alone. The database starts empty at every run (backend/config/
// browser_database.py), before Django connects to it; e2e/global-setup.ts then fills it.
const { env, childEnv, webPort, frontendPort } = browserTests();
// Both servers end with this process, also when it is stopped half way and can't end them itself.
const whileThisRuns = `uv run python ../tools/run_while.py ${process.pid}`;

// Playwright's own browser, or, in a cloud session whose network blocks its download, the Chrome that is there.
const chrome = childEnv["CLAUDE_CODE_REMOTE"] === "true" && childEnv["CHROME_PATH"];
const launchOptions =
  chrome && !existsSync(chromium.executablePath()) ? { executablePath: chrome } : {};

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  // One at a time: the specs share one database of demo logins.
  workers: 1,
  fullyParallel: false,
  forbidOnly: true,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: "retain-on-failure",
    launchOptions,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command:
        "uv run python -m config.browser_database && " +
        `${whileThisRuns} uv run python manage.py runserver 127.0.0.1:${webPort} --noreload`,
      cwd: "../backend",
      url: `http://127.0.0.1:${webPort}/api/health`,
      env,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `${whileThisRuns} pnpm exec vite --port ${frontendPort} --strictPort`,
      url: `http://127.0.0.1:${frontendPort}`,
      env,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
