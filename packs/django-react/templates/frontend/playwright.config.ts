import { defineConfig, devices } from "@playwright/test";

import { worktree } from "./worktree.ts";

// `make e2e` runs the browser tests against this worktree's own servers: Django on its port and
// the Vite dev server (which proxies to Django) on the port above it. A server that is already
// running there (your `make dev`) is used as it is.
const { env, webPort, frontendPort } = worktree();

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
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run python backend/manage.py runserver 127.0.0.1:${webPort} --noreload`,
      cwd: "..",
      url: `http://127.0.0.1:${webPort}/api/health`,
      env,
      reuseExistingServer: true,
      timeout: 120_000,
    },
    {
      command: `pnpm exec vite --port ${frontendPort} --strictPort`,
      url: `http://127.0.0.1:${frontendPort}`,
      env,
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
