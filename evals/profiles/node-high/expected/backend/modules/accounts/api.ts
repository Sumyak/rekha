/** The accounts module's public functions: the only file other modules import from `accounts`. */
import { and, eq } from "drizzle-orm";
import type { FastifyRequest } from "fastify";

import { type Db, Refused, scoped } from "#modules/core/api.ts";

import { hashPassword } from "./passwords.ts";
import { isRole, type Role, ROLES, roleScreens } from "./roles.ts";
import { sessions, users } from "./tables.ts";

export { guard } from "./guard.ts";
export { type Role, ROLES, roleScreens, users };
export type User = Omit<typeof users.$inferSelect, "passwordHash">;

/** A route's `config`: only these roles get in. */
export const requireRole = (...roles: [Role, ...Role[]]): { roles: readonly Role[] } => ({ roles });

/** A route's `config`, for the routes a screen calls: `config: requireScreen("orders")`. The roles that have the screen
 * in the screen map get in, and every other role gets a 403. */
export function requireScreen(screen: string): { roles: readonly Role[] } {
  const roles = ROLES.filter((role) => roleScreens[role].includes(screen));
  if (!roles.length) {
    throw new Error(
      `No role has the screen ${JSON.stringify(screen)}. Fix: use a screen id from frontend/src/app/nav.ts ` +
        "(`make screens NAME=...` lists them), or add the screen with `make new-screen`.",
    );
  }
  return { roles };
}

/** The signed-in user, or a 401. */
export function currentUser(request: FastifyRequest): User {
  if (!request.user) throw new Refused(401, "Sign in first.");
  return request.user;
}

/** One transaction in the signed-in user's organisation: `inMyOrganisation(request, (db) => service.list(db))`. */
export function inMyOrganisation<T>(
  request: FastifyRequest,
  work: (db: Db) => Promise<T>,
  options?: { readOnly?: boolean },
): Promise<T> {
  const { organisationId } = currentUser(request);
  if (organisationId === null) throw new Refused(403, "You don't belong to an organisation.");
  return scoped(organisationId, work, options);
}

interface NewUser {
  email: string;
  role: Role;
  password: string;
  organisationId: number | null;
}

const row = async ({ email, role, password, ...rest }: NewUser) => {
  if (!isRole(role))
    throw new Error(`${JSON.stringify(role)} isn't one of the roles (${ROLES.join(", ")}). Fix: use one of them.`);
  return { ...rest, email: email.trim().toLowerCase(), role, passwordHash: await hashPassword(password) };
};

/** Make a user. There is no public sign-up: people are made by the seed data or by who runs the product. A 409 when
 * somebody signs in with this email already, in any organisation: don't look first, `scoped` sees its own people only. */
export async function createUser(db: Db, user: NewUser): Promise<User> {
  const [made] = await db
    .insert(users)
    .values(await row(user))
    .onConflictDoNothing({ target: users.email })
    .returning();
  if (!made) throw new Refused(409, "Somebody already signs in with this email.");
  return made;
}

/** Make the user, or bring the existing one back to this role and password and sign-in allowed (the seed data). */
export async function ensureUser(db: Db, user: NewUser): Promise<User> {
  const values = { ...(await row(user)), isActive: true };
  const [made] = await db.insert(users).values(values).onConflictDoUpdate({ target: users.email, set: values }).returning();
  return made!;
}

/** Give who signs in with this email a new password, and sign them out everywhere. False: nobody does, or they are
 * switched off. */
export async function newPassword(db: Db, email: string, password: string): Promise<boolean> {
  const values = { passwordHash: await hashPassword(password) };
  const [user] = await db
    .update(users)
    .set(values)
    .where(and(eq(users.email, email.trim().toLowerCase()), eq(users.isActive, true)))
    .returning();
  if (user) await db.delete(sessions).where(eq(sessions.userId, user.id));
  return user !== undefined;
}
