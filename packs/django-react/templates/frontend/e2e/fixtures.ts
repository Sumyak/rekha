// What every browser spec uses: `test` with `asRole(role)` (signed in as that role's demo login,
// without going through the form), the demo login's details, and `useSeedRestore()`.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { expect, test as base } from "@playwright/test";

import type { Role } from "../src/shared/roles";
import { worktree } from "../worktree.ts";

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

export const test = base.extend<Fixtures>({
  asRole: async ({ page }, use) => {
    await use(async (role) => {
      await page.request.get("/_allauth/browser/v1/config"); // the first CSRF cookie
      const cookies = await page.context().cookies();
      const token = cookies.find((cookie) => cookie.name === "csrftoken")?.value ?? "";
      const response = await page.request.post("/_allauth/browser/v1/auth/login", {
        data: { email: demoEmail(role), password: DEMO_PASSWORD },
        headers: { "X-CSRFToken": token },
      });
      expect(
        response.ok(),
        `signing in as ${role} (is the seed data there? \`make dev\` makes it)`,
      ).toBe(true);
    });
  },
});

/** Put the demo data back as seed.py made it. */
export function restoreSeed(): void {
  const root = fileURLToPath(new URL("../..", import.meta.url));
  const { env } = worktree();
  execFileSync("uv", ["run", "python", "backend/seed.py"], {
    cwd: root,
    env: { ...process.env, ...env },
    stdio: "pipe",
  });
}

/** Call once at the top of a spec file: the demo data is restored after the file's tests, so a test that changes it can't hurt the next file. */
export function useSeedRestore(): void {
  test.afterAll(() => {
    restoreSeed();
  });
}
