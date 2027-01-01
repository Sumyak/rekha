// What every browser spec uses: `test` with `asRole(role)` (signed in as that role's demo login,
// without going through the form), the demo login's details, and `useSeedRestore()`.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test as base, type BrowserContext } from "@playwright/test";

import type { Role } from "../src/shared/roles";
import { browserTests } from "../worktree.ts";

export { expect };

// The same as the backend's seed: made up, and only ever works on an empty local database.
export const DEMO_PASSWORD = "demo-password-not-a-secret";

export function demoEmail(role: Role): string {
  return `${role}@example.test`;
}

type Fixtures = {
  /** Sign this browser in as the role's demo login. Use the sign-in form itself in the sign-in spec. */
  asRole: (role: Role) => Promise<void>;
};

type Session = Awaited<ReturnType<BrowserContext["cookies"]>>;

// The server lets one address sign in 30 times a minute, and there is a test for every screen and role, so a role's
// session is kept for the tests that follow: in a file, because several tests run at once, each in a process of its
// own, and Playwright starts a new process after a test that failed. One that has ended (signed out, or its login
// was put back) is made anew, and waits when the minute is full. Playwright empties test-results when a run starts.
const FULL_MINUTE = 65_000;
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const SESSIONS = fileURLToPath(new URL("../test-results/.sessions/", import.meta.url));

function keptSession(role: Role): Session | undefined {
  const file = `${SESSIONS}${role}.json`;
  return existsSync(file) ? (JSON.parse(readFileSync(file, "utf8")) as Session) : undefined;
}

function keepSession(role: Role, session: Session): void {
  const file = `${SESSIONS}${role}.json`;
  writeFileSync(`${file}.new`, JSON.stringify(session));
  renameSync(`${file}.new`, file); // at once: another process never reads half a file
}

/** Only one process at a time signs a role in; the others wait and use its session. A process that was stopped
 * while it did leaves its turn behind, so nobody waits longer than a sign-in can take. */
async function inTurn(role: Role, work: () => Promise<void>): Promise<void> {
  const turn = `${SESSIONS}${role}.turn`;
  mkdirSync(SESSIONS, { recursive: true });
  let mine = false;
  for (let waited = 0; !mine && waited < FULL_MINUTE + 5_000; waited += 100) {
    try {
      mkdirSync(turn);
      mine = true;
    } catch {
      await pause(100);
    }
  }
  try {
    await work();
  } finally {
    rmSync(turn, { recursive: true, force: true });
  }
}

export const test = base.extend<Fixtures>({
  asRole: async ({ page }, use) => {
    const signedIn = async (role: Role) => {
      const kept = keptSession(role);
      if (!kept) return false;
      await page.context().addCookies(kept);
      return (await page.request.get("/api/accounts/me")).ok();
    };
    const signIn = async (role: Role) => {
      if (await signedIn(role)) return; // while this one waited its turn
      await page.context().clearCookies(); // somebody else may be signed in here
      await page.request.get("/_allauth/browser/v1/config"); // the first CSRF cookie
      const cookies = await page.context().cookies();
      const token = cookies.find((cookie) => cookie.name === "csrftoken")?.value ?? "";
      const send = () =>
        page.request.post("/_allauth/browser/v1/auth/login", {
          data: { email: demoEmail(role), password: DEMO_PASSWORD },
          headers: { "X-CSRFToken": token },
        });
      let response = await send();
      for (let waited = 0; response.status() === 429 && waited < FULL_MINUTE; waited += 5_000) {
        await pause(5_000);
        response = await send();
      }
      expect(
        response.ok(),
        response.status() === 429
          ? `signing in as ${role}: the server had too many sign-ins for over a minute (429); use asRole, which keeps the session`
          : `signing in as ${role} (${response.status()}; e2e/global-setup.ts makes the demo logins: did it run?)`,
      ).toBe(true);
      keepSession(role, await page.context().cookies());
    };
    await use(async (role) => {
      if (await signedIn(role)) return;
      base.setTimeout(base.info().timeout + 2 * FULL_MINUTE); // what it waits for isn't the test's own time
      await inTurn(role, () => signIn(role));
    });
  },
});

/** Put the demo logins back as the seed made them, in the browser tests' own database. */
export function restoreSeed(): void {
  const root = fileURLToPath(new URL("../..", import.meta.url));
  execFileSync("uv", ["run", "python", "backend/seed.py"], {
    cwd: root,
    env: browserTests().childEnv,
    stdio: "pipe",
  });
}

/** Call once at the top of a spec file: the demo logins are put back after the file's tests, so a test that
 * changes one can't hurt the next file. Rows a test adds stay until the next run, which starts empty. */
export function useSeedRestore(): void {
  test.afterAll(() => {
    restoreSeed();
  });
}
