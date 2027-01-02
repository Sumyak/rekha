// Before the first spec: the browser tests' own database (empty when the backend started, see playwright.config.ts)
// is migrated and the demo logins exist.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { browserTests } from "../worktree.ts";

export default function globalSetup(): void {
  const root = fileURLToPath(new URL("../..", import.meta.url));
  const options = { cwd: root, env: browserTests().childEnv, stdio: "inherit" } as const;
  execFileSync("node", ["backend/config/migrate.ts"], {
    ...options,
    stdio: ["ignore", "ignore", "inherit"], // a line for every migration, from the first one on; a fault still shows
  });
  execFileSync("node", ["backend/seed.ts"], options);
}
