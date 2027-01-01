import { existsSync } from "node:fs";
import { availableParallelism } from "node:os";

import { chromium, defineConfig, devices } from "@playwright/test";

import { browserTests } from "./worktree.ts";

// `make e2e` runs the browser tests on their own database and their own servers (the backend, and the built frontend with
// a proxy to it: a built page opens about four times as fast as the dev server's), so what a test makes up never
// shows in the app you open with `make dev`, and a `make dev` that is running is left alone. The database starts empty at every run, before the
// backend connects to it; e2e/global-setup.ts then fills it.
const { env, childEnv, webPort, frontendPort } = browserTests();
// Both servers end with this process, also when it is stopped half way and can't end them itself.
const whileThisRuns = `uv run python ../tools/run_while.py ${process.pid}`;
const built = "node_modules/.browser-tests";

// Playwright's own browser, or, in a cloud session whose network blocks its download, the Chrome that is there.
const chrome = childEnv["CLAUDE_CODE_REMOTE"] === "true" && childEnv["CHROME_PATH"];
const launchOptions =
  chrome && !existsSync(chromium.executablePath()) ? { executablePath: chrome } : {};

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  workers: Math.min(4, Math.max(2, availableParallelism() - 1)),
  forbidOnly: true,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: "retain-on-failure",
    launchOptions,
  },
  projects: [
    // One at a time: these specs sign people out and change rows, and share one database of demo logins.
    {
      name: "flows",
      testIgnore: "**/e2e/rules/**",
      workers: 1,
      use: { ...devices["Desktop Chrome"] },
    },
    // Several at once, when the others are done: these only open pages, one test for each screen and role, so
    // an app of forty screens has well over a hundred. They see the rows the flows made, too.
    // When a flow fails, Playwright leaves these out, and `make e2e ONLY=frontend/e2e/rules` runs them.
    {
      name: "rules",
      testDir: "./e2e/rules",
      fullyParallel: true,
      dependencies: ["flows"],
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: [
        // An empty database of its own, then the API.
        "uv run python -m config.browser_database",
        `${whileThisRuns} uv run python manage.py runserver 127.0.0.1:${webPort} --noreload`,
      ].join(" && "),
      cwd: "../backend",
      url: `http://127.0.0.1:${webPort}/api/health`,
      env,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command:
        `pnpm exec vite build --logLevel error --outDir ${built} && ` +
        `${whileThisRuns} pnpm exec vite preview --outDir ${built} --port ${frontendPort} --strictPort`,
      url: `http://127.0.0.1:${frontendPort}`,
      env,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
