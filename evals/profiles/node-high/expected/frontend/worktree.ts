// This worktree's ports, as `make` sets them for the backend (tools/worktree_env.py is the one place
// they come from, so a shell override such as APP_WEB_PORT=9000 reaches here too). Used by the
// Vite and Playwright configs and the browser tests' setup; nothing in `src/` imports it. The one
// frontend file outside src/lib/config.ts that reads the environment (R-ENV).
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const FRONTEND_PORT_OFFSET = 1000; // the Makefile and tools/setup.py use the same offset

export type Worktree = {
  /** Variables the backend needs (database name and port, web port). */
  env: Record<string, string>;
  /** What a command started from here gets: this process's environment with `env` on top. */
  childEnv: Record<string, string | undefined>;
  webPort: number;
  frontendPort: number;
};

/** The folder's own database and ports, the ones `make dev` uses. */
export function worktree(): Worktree {
  return read();
}

/** The browser tests' own database and ports: never the data or the servers of `make dev`. */
export function browserTests(): Worktree {
  return read("--browser-tests");
}

function read(...options: string[]): Worktree {
  const script = fileURLToPath(new URL("../tools/worktree_env.py", import.meta.url));
  let out: string;
  try {
    out = execFileSync(
      "uv",
      ["run", "--no-project", "--python", "3.13", "python", script, ...options],
      {
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
      },
    );
  } catch (error) {
    throw new Error(
      `Could not read this worktree's ports from tools/worktree_env.py (${String(error)}). ` +
        "Fix: install uv and run from the repo's own folder.",
      { cause: error },
    );
  }
  const env: Record<string, string> = {};
  for (const line of out.split("\n")) {
    const at = line.indexOf("=");
    if (at > 0) env[line.slice(0, at)] = line.slice(at + 1).trim();
  }
  const webPort = Number(env["APP_WEB_PORT"]);
  const childEnv = { ...process.env, ...env };
  return { env, childEnv, webPort, frontendPort: webPort + FRONTEND_PORT_OFFSET };
}
