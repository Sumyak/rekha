/** The browser tests' own database, emptied at the start of every run, so that what they make up never lands in the
 * list its owner opens in `make dev`. tools/worktree_env.py names it `<this folder's database>_e2e`.
 *
 * Only a name with that ending is ever dropped, and only a database this file made (it leaves a comment on each) or one
 * with nothing in it. So the database you type your own data into can't be, even if you gave it such a name.
 */
import pg from "pg";

import { localDatabase, settings } from "#config/env.ts";

const ENDING = "_e2e"; // the same as tools/worktree_env.py's BROWSER_TESTS_ENDING
const MADE_HERE = "made by the browser tests, which empty it at every run";

async function on<T>(database: string, work: (client: pg.Client) => Promise<T>): Promise<T> {
  const client = new pg.Client({ connectionString: localDatabase(database) });
  await client.connect();
  try {
    return await work(client);
  } finally {
    await client.end();
  }
}

async function mayBeSomeones(name: string): Promise<boolean> {
  const { rows } = await on("postgres", (client) =>
    client.query<{ comment: string | null }>(
      "select shobj_description(oid, 'pg_database') as comment from pg_database where datname = $1",
      [name],
    ),
  );
  if (!rows[0] || rows[0].comment === MADE_HERE) return false;
  const inside = await on(name, (client) =>
    client.query(
      "select from pg_class join pg_namespace n on n.oid = relnamespace where nspname <> 'information_schema' and nspname not like 'pg\\_%' limit 1",
    ),
  );
  return inside.rows.length > 0;
}

/** Drop the browser tests' database, whoever is still connected to it, and make it again with nothing in it. */
export async function startEmpty(name: string): Promise<void> {
  if (settings.live) throw new Error("This is the live site, so no database is emptied. Nothing was changed.");
  if (!name.endsWith(ENDING) || name === ENDING || Buffer.byteLength(name) > 63) {
    throw new Error(
      `\`${name}\` isn't the browser tests' own database. Nothing was changed. Fix: run the browser tests with \`make e2e\`, which names it.`,
    );
  }
  if (await mayBeSomeones(name)) {
    throw new Error(
      `The database \`${name}\` has data in it that the browser tests didn't make, so it may be yours. Nothing was changed. ` +
        "Fix: give yours another name (`ALTER DATABASE ... RENAME TO ...`), then run `make e2e` again.",
    );
  }
  await on("postgres", async (client) => {
    await client.query(`drop database if exists ${client.escapeIdentifier(name)} with (force)`);
    await client.query(`create database ${client.escapeIdentifier(name)}`);
    await client.query(`comment on database ${client.escapeIdentifier(name)} is ${client.escapeLiteral(MADE_HERE)}`);
  });
}

if (import.meta.main) {
  try {
    await startEmpty(settings.databaseName);
  } catch (error) {
    console.error((error as Error).message);
    process.exitCode = 1;
  }
}
