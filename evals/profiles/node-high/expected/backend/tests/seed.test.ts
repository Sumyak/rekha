/** The demo logins (seed.ts): one for each role, mended by a second run, and never on a live site. */
import { eq } from "drizzle-orm";
import { expect, test, vi } from "vitest";

import { settings } from "#config/env.ts";
import { ROLES, users } from "#modules/accounts/api.ts";
import { unscoped } from "#modules/core/api.ts";
import { client } from "#tests/setup.ts";

import { DEMO_PASSWORD, demoEmail, seed } from "../seed.ts";

const signIn = (email: string) => client().post("/_auth/auth/login", { email, password: DEMO_PASSWORD });

test("one made-up login for each role, which a second run mends", async () => {
  const emails = await seed();
  expect(emails).toEqual(ROLES.map(demoEmail));
  const changed = { isActive: false, role: "nobody" };
  await unscoped("a test", (db) => db.update(users).set(changed).where(eq(users.email, emails[0]!)));
  await seed();
  for (const email of emails) {
    expect(email).toMatch(/@example\.test$/);
    expect((await signIn(email)).status).toBe(200);
  }
  expect(await unscoped("a test", (db) => db.$count(users))).toBe(ROLES.length);
});

test("it refuses where real people sign in", async () => {
  vi.spyOn(settings, "live", "get").mockReturnValue(true);
  await expect(seed()).rejects.toThrow("live site");
});
