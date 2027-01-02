/** Before any test: an up-to-date database that each test process copies (tests/setup.ts). Two runs at once (yours and a
 * reviewer's) each get names of their own, held by a lock that Postgres drops when the run ends, however it ends. */
import pg from "pg";

import { localDatabase, settings, useDatabase } from "#config/env.ts";
import { migrateDatabase } from "#config/migrate.ts";
import { loadModules } from "#config/modules.ts";
import { prepareQueues } from "#modules/core/jobs.ts";

export default async function start(): Promise<() => Promise<void>> {
  const client = new pg.Client({ connectionString: localDatabase("postgres") });
  await client.connect();
  let name = "";
  for (let n = 1; ; n++) {
    name = `test${n}_${settings.databaseName}`.slice(0, 55);
    const { rows } = await client.query<{ free: boolean }>("select pg_try_advisory_lock(hashtextextended($1, 0)) as free", [
      name,
    ]);
    if (rows[0]!.free) break;
  }
  const dropAll = async () => {
    const { rows } = await client.query<{ datname: string }>("select datname from pg_database where starts_with(datname, $1)", [
      name,
    ]);
    for (const { datname } of rows) await client.query(`drop database ${client.escapeIdentifier(datname)} with (force)`);
  };
  await dropAll(); // what a run that was killed left
  await client.query(`create database ${client.escapeIdentifier(name)}`);
  await migrateDatabase(localDatabase(name));
  await loadModules();
  await prepareQueues(localDatabase(name));
  useDatabase(name);
  return async () => {
    await dropAll();
    await client.end();
  };
}
