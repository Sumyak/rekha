// What every browser spec uses: `test` with `asRole(role)` (signed in as that role's demo login,
// without going through the form), the demo login's details, and `useSeedRestore()`.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { expect, test as base, type BrowserContext } from "@playwright/test";

import type { Role } from "../src/shared/roles";
import { browserTests } from "../worktree.ts";

export { expect };

// The same as backend/seed.py: made up, and only ever works on an empty local database.
export const DEMO_PASSWORD = "demo-password-not-a-secret";

export function demoEmail(role: Role): string {
  return `${role}@example.test`;
}

type Fixtures = {
  /** Sign this browser in as the role's demo login. Use the sign-in form itself in the sign-in spec. */
  asRole: (role: Role) => Promise<void>;
};

// The server lets one address sign in 30 times a minute, and there is a test for every screen, so a role's session
// is kept for the tests that follow. One that has ended (signed out, or its login was put back) is made anew.
const sessions = new Map<Role, Awaited<ReturnType<BrowserContext["cookies"]>>>();

export const test = base.extend<Fixtures>({
  asRole: async ({ page }, use) => {
    await use(async (role) => {
      const kept = sessions.get(role);
      if (kept) {
        await page.context().addCookies(kept);
        if ((await page.request.get("/api/accounts/me")).ok()) return;
      }
      await page.context().clearCookies(); // somebody else may be signed in here
      await page.request.get("/_allauth/browser/v1/config"); // the first CSRF cookie
      const cookies = await page.context().cookies();
      const token = cookies.find((cookie) => cookie.name === "csrftoken")?.value ?? "";
      const response = await page.request.post("/_allauth/browser/v1/auth/login", {
        data: { email: demoEmail(role), password: DEMO_PASSWORD },
        headers: { "X-CSRFToken": token },
      });
      expect(
        response.ok(),
        response.status() === 429
          ? `signing in as ${role}: the server had too many sign-ins in a minute (429); use asRole, which keeps the session`
          : `signing in as ${role} (${response.status()}; e2e/global-setup.ts makes the demo logins: did it run?)`,
      ).toBe(true);
      sessions.set(role, await page.context().cookies());
    });
  },
});

/** Put the demo logins back as seed.py made them, in the browser tests' own database. */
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
