/** What every test gets, and the helpers tests import: `import { clientAs, runJob } from "#tests/setup.ts"`.
 *
 * Each test's changes are rolled back after it. A test that never touches the database pays nothing for that.
 * `vi.setSystemTime(...)` moves the clock, which goes back after the test.
 */
import type { FastifyInstance, InjectOptions } from "fastify";
import pg from "pg";
import { afterAll, afterEach, beforeEach, vi } from "vitest";

import { buildApp } from "#config/app.ts";
import { localDatabase, settings } from "#config/env.ts";
import { migrateDatabase } from "#config/migrate.ts";
import { loadModules } from "#config/modules.ts";
import { createUser, type Role } from "#modules/accounts/api.ts";
import { organisations, unscoped } from "#modules/core/api.ts";
import { forgetFakes } from "#modules/core/adapters.ts";
import { closeDatabase, forTests } from "#modules/core/db.ts";
import { declaredJobs, runNow } from "#modules/core/jobs.ts";
import { actionsNamed, leaveAsACrash, run as runAction } from "#modules/core/later.ts";

const PASSWORD = "test-password-not-a-secret";
const template = settings.databaseName.replace(/_w\d+$/, "");

/** A statement on the server itself, outside every test's database. */
async function server(...statements: string[]): Promise<void> {
  const client = new pg.Client({ connectionString: localDatabase("postgres") });
  await client.connect();
  try {
    for (const statement of statements) await client.query(statement);
  } finally {
    await client.end();
  }
}
const fresh = (name: string, from = "") =>
  server(`drop database if exists "${name}" with (force)`, `create database "${name}"${from && ` template "${from}"`}`);

await loadModules();
let ready: Promise<void> | undefined;
beforeEach(() => forTests.hold(() => (ready ??= fresh(settings.databaseName, template))));
afterEach(async () => {
  vi.useRealTimers();
  forgetFakes();
  if (await forTests.release()) ready = undefined; // it really committed: the next test gets a new copy
});
afterAll(async () => {
  await app?.then((built) => built.close());
  await closeDatabase();
});

/** From here on this test's transactions really commit, on connections of their own: for a test where two things happen
 * at once. Call it first. The database is made new after the test. */
export const commits = (): void => forTests.commit();

/** An organisation, for a test: `const shop = await organisation();` */
export async function organisation(name = "Test organisation"): Promise<number> {
  const [made] = await unscoped("a test", (db) => db.insert(organisations).values({ name }).returning());
  return made!.id;
}

let app: Promise<FastifyInstance> | undefined;
type Method = "get" | "post" | "put" | "patch" | "delete";
type Send = (
  url: string,
  body?: object,
  options?: InjectOptions,
) => Promise<{ status: number; body: any; headers: Record<string, unknown> }>; // eslint-disable-line @typescript-eslint/no-explicit-any -- a test reads any answer
export type Client = Record<Method, Send>;

/** Calls the API as a browser with these cookies does: `(await client().get("/api/health")).status`. */
export function client(cookies: Record<string, string> = {}, of?: FastifyInstance): Client {
  const all = { csrftoken: "a-token", ...cookies };
  const send =
    (method: Method): Send =>
    async (url, body, options = {}) => {
      const built = of ?? (await (app ??= buildApp()));
      const headers = { "x-csrftoken": all.csrftoken, ...options.headers };
      const answer = await built.inject({ ...options, method, url, cookies: all, headers, ...(body ? { payload: body } : {}) });
      for (const { name, value } of answer.cookies) (all as Record<string, string>)[name] = value;
      const json = String(answer.headers["content-type"]).startsWith("application/json");
      return { status: answer.statusCode, body: json ? answer.json() : answer.body, headers: answer.headers };
    };
  return { get: send("get"), post: send("post"), put: send("put"), patch: send("patch"), delete: send("delete") };
}

let made = 0;
/** The same, signed in as a new user with that role, of that organisation, or (null) of none. */
export async function clientAs(role: Role, organisationId: number | null, of?: FastifyInstance): Promise<Client> {
  const email = `${role}-${++made}@example.test`;
  await unscoped("a test", (db) => createUser(db, { email, role, password: PASSWORD, organisationId }));
  const signedIn = client({}, of);
  const { status } = await signedIn.post("/_auth/auth/login", { email, password: PASSWORD });
  if (status !== 200) throw new Error(`The test's user can't sign in (${status}).`);
  return signedIn;
}

/** Run a job now, as the worker would: `await runJob("orders.expire_unpaid")`, with its `data` if it takes any. */
export const runJob = runNow;
/** Every job there is, as `{ name, cron }`; `cron` is null for one that only runs when it is queued. */
export { declaredJobs };

/** The later actions recorded under a name, oldest first: `id`, `key`, `status`, `tries`, `lastError`. */
export const laterActions = actionsNamed;

/** Run each later action recorded under a name, oldest first, as the worker would: one that is done, failed or not due
 * yet is left as it is. `crash: true`: the worker dies right after the handler ran, so nobody wrote down that it did, and
 * the next run does it again. */
export async function runLater(name: string, { crash = false } = {}): Promise<void> {
  for (const { id } of await actionsNamed(name)) {
    await runAction(id);
    if (crash) await leaveAsACrash(id);
  }
}

/** For a migration that changes rows which are there already: the tables as the migration `upTo` leaves them, for plain
 * SQL, and `migrate()` to run the later ones over it.
 *
 *     await migrated("0003_orders", async (old, migrate) => {
 *       await old.query("insert into orders ...");
 *       await migrate();
 *       expect((await old.query("select ...")).rows).toEqual([...]);
 *     });
 */
export async function migrated(
  upTo: string,
  work: (old: pg.Client, migrate: () => Promise<unknown>) => Promise<void>,
): Promise<void> {
  const name = `${settings.databaseName}_old`;
  await fresh(name);
  await migrateDatabase(localDatabase(name), { upTo });
  const old = new pg.Client({ connectionString: localDatabase(name) });
  await old.connect();
  try {
    await work(old, () => migrateDatabase(localDatabase(name)));
  } finally {
    await old.end();
    await server(`drop database "${name}" with (force)`);
  }
}
