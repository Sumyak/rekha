/** Make a login on the live site, where there is no demo data and no public sign-up, or give somebody who forgot theirs a
 * new password.
 *
 *     node backend/config/add_person.ts --email a@example.com --role owner --organisation "Name"   and --new-organisation to make it
 *     node backend/config/add_person.ts --email a@example.com --new-password
 *
 * It makes up the password and prints it once. Only its hash is kept.
 */
import { randomBytes } from "node:crypto";
import { parseArgs } from "node:util";

import { eq } from "drizzle-orm";
import { z } from "zod";

import { createUser, newPassword, ROLES } from "#modules/accounts/api.ts";
import { type Db, organisations, unscoped } from "#modules/core/api.ts";
import { closeDatabase } from "#modules/core/db.ts";

const options = {
  email: { type: "string", default: "" },
  role: { type: "string", default: "" },
  organisation: { type: "string", default: "" },
  "new-organisation": { type: "boolean", default: false },
  "new-password": { type: "boolean", default: false },
} as const;

/** Do what the command's words say, and give the password it made up. */
export async function addPerson(args: string[]): Promise<string> {
  const { values: given } = parseArgs({ args, options });
  const email = given.email.trim();
  const role = ROLES.find((each) => each === given.role);
  const password = randomBytes(15).toString("base64url");
  if (!z.email().safeParse(email).success) throw new Error("This isn't an email address. Fix: check --email.");
  if (!given["new-password"] && !role) throw new Error(`Which role? Fix: add --role, one of ${ROLES.join(", ")}.`);
  await unscoped("somebody who runs the product makes a login", async (db) => {
    if (role && !given["new-password"]) {
      const organisationId = await organisationOf(db, given.organisation.trim(), given["new-organisation"]);
      await createUser(db, { email, role, password, organisationId });
    } else if (!(await newPassword(db, email, password)))
      throw new Error("Nobody signs in with this email, or they are switched off. Fix: check it, or leave --new-password off.");
  });
  return password;
}

async function organisationOf(db: Db, name: string, isNew: boolean): Promise<number> {
  if (!name) throw new Error("Which organisation? Fix: add --organisation.");
  const found = await db.select().from(organisations).where(eq(organisations.name, name));
  if (found.length > 1 || (found.length && isNew))
    throw new Error("There is an organisation of that name already. Fix: give a new one another name.");
  if (!found.length && !isNew)
    throw new Error("There is no organisation of that name. Fix: check it, or add --new-organisation.");
  const [organisation] = isNew ? await db.insert(organisations).values({ name }).returning() : found;
  return organisation!.id;
}

if (import.meta.main) {
  try {
    console.log(`They can sign in now. The password, shown only here: ${await addPerson(process.argv.slice(2))}`);
  } catch (error) {
    console.error((error as Error).message);
    process.exitCode = 1;
  }
  await closeDatabase();
}
