/** Sessions: a long random token in the browser's cookie, and its hash in the database. */
import { createHash, randomBytes } from "node:crypto";

import { and, count, eq, getTableColumns, gt, inArray, lt, sql } from "drizzle-orm";

import { type Db, now, Refused, wholeProduct } from "#modules/core/api.ts";

import { isPassword } from "./passwords.ts";
import { sessions, signInFailures, users } from "./tables.ts";

const DAY = 24 * 60 * 60 * 1000;
export const SESSION_DAYS = 14;
const WINDOW = 5 * 60 * 1000;
const MOST = { email: 5, address: 50 }; // wrong tries in five minutes, before the next is refused unheard

const hash = (text: string): string => createHash("sha256").update(text).digest("hex");
/** Sessions and sign-in belong to a person, in no organisation. Here too for what somebody changes of their own. */
const signingIn = <T>(work: (db: Db) => Promise<T>) => wholeProduct("a person's own sign-in", work);
const { passwordHash: _, ...known } = getTableColumns(users);

/** The user a session's token belongs to, while it holds and they may sign in. */
export async function userOf(token: string | undefined) {
  if (!token) return null;
  const [user] = await signingIn((db) =>
    db
      .select(known)
      .from(sessions)
      .innerJoin(users, eq(users.id, sessions.userId))
      .where(and(eq(sessions.tokenHash, hash(token)), gt(sessions.expiresAt, now()), eq(users.isActive, true))),
  );
  return user ?? null;
}

/** A new session's token for the right email and password, or null. Too many wrong ones: 429. */
export async function signIn(email: string, password: string, address: string): Promise<string | null> {
  const who = { email: hash(email.trim().toLowerCase()), address: hash(address) };
  const since = new Date(now().getTime() - WINDOW);
  // A try counts as wrong until the password turns out right, so many at once can't outrun the limit.
  const { user, tries } = await signingIn(async (db) => {
    for (const kind of ["email", "address"] as const) {
      await db.execute(sql`select pg_advisory_xact_lock(hashtextextended(${kind + who[kind]}, 0))`); // one by one
      const recent = and(eq(signInFailures.who, who[kind]), gt(signInFailures.at, since));
      const [found] = await db.select({ failures: count() }).from(signInFailures).where(recent);
      if (found!.failures >= MOST[kind]) throw new Refused(429, "Too many tries. Wait a few minutes and try again.");
    }
    const tries = [who.email, who.address].map((each) => ({ who: each, at: now() }));
    const written = await db.insert(signInFailures).values(tries).returning({ id: signInFailures.id });
    const [user] = await db.select().from(users).where(eq(users.email, email.trim().toLowerCase()));
    return { user, tries: written.map(({ id }) => id) };
  });
  const right = await isPassword(password, user?.passwordHash); // outside the transaction: it takes a while on purpose
  if (!right || !user?.isActive) return null;
  return signingIn(async (db) => {
    await db.delete(signInFailures).where(inArray(signInFailures.id, tries));
    await db.delete(signInFailures).where(lt(signInFailures.at, since));
    await db.delete(signInFailures).where(eq(signInFailures.who, who.email));
    await db.delete(sessions).where(lt(sessions.expiresAt, now()));
    const token = randomBytes(32).toString("base64url");
    const expiresAt = new Date(now().getTime() + SESSION_DAYS * DAY);
    await db.insert(sessions).values({ tokenHash: hash(token), userId: user.id, expiresAt });
    return token;
  });
}

export async function signOut(token: string): Promise<void> {
  await signingIn((db) => db.delete(sessions).where(eq(sessions.tokenHash, hash(token))));
}
