/** Made-up demo data: one demo login for each role.
 *
 * `make dev` runs this and prints the logins, so there is always someone to sign in as on your own machine. It is safe
 * to run again (it brings the demo logins back to what they should be and adds nothing twice), and it refuses to run
 * where real people sign in. Everything here is invented: example.test can never be a real address. The browser tests
 * sign in with these logins on a database of their own, and run this again after each spec file.
 */
import { eq } from "drizzle-orm";

import { settings } from "#config/env.ts";
import { ensureUser, ROLES } from "#modules/accounts/api.ts";
import { organisations, unscoped } from "#modules/core/api.ts";
import { closeDatabase } from "#modules/core/db.ts";

// One password for every demo login. It is made up, and it only ever works on a local database.
export const DEMO_PASSWORD = "demo-password-not-a-secret";
export const demoEmail = (role: string): string => `${role}@example.test`;

/** Make the demo data, and give the demo emails. It adds and mends; it never deletes a row. */
export async function seed(): Promise<string[]> {
  if (settings.live)
    throw new Error(
      "This is the live site, and the seed data makes logins with a shared password. Fix: run it on your own machine.",
    );
  return unscoped("the demo organisation and its people", async (db) => {
    const name = "Demo organisation";
    const [found] = await db.select().from(organisations).where(eq(organisations.name, name));
    const organisation = found ?? (await db.insert(organisations).values({ name }).returning())[0]!;
    for (const role of ROLES) {
      await ensureUser(db, { email: demoEmail(role), role, password: DEMO_PASSWORD, organisationId: organisation.id });
    }
    return ROLES.map(demoEmail);
  });
}

if (import.meta.main) {
  const emails = await seed();
  console.log(`Demo logins (password ${DEMO_PASSWORD}):\n${emails.map((email) => `  ${email}`).join("\n")}`);
  await closeDatabase();
}
