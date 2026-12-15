// Before the first spec: the database is migrated and the demo logins exist.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { worktree } from "../worktree.ts";

export default function globalSetup(): void {
  const root = fileURLToPath(new URL("../..", import.meta.url));
  const options = { cwd: root, env: worktree().childEnv, stdio: "inherit" } as const;
  execFileSync("uv", ["run", "python", "backend/manage.py", "migrate", "--noinput"], options);
  execFileSync("uv", ["run", "python", "backend/seed.py"], options);
}
