/** The only file that reads environment variables (Rule R-ENV). Everything else imports `settings` from here.
 *
 * A setting that is missing, or isn't the kind of value it should be, stops the app at start with a message that
 * names it and never shows its value. No `.env` file is read: values come from the shell, `make` (which sets this
 * worktree's database name and ports) or the host's settings.
 */
import { readFileSync } from "node:fs";

import { z } from "zod";

export class MissingSetting extends Error {}

/** A key: the text of the file `<name>_FILE` names, so it never shows in a command or a log, or else the value of
 * `name`. With a `fallback` it may be missing, and the adapter says it isn't connected. */
export function secret(name: string, fallback?: string): string {
  const path = process.env[`${name}_FILE`]?.trim();
  let value = process.env[name]?.trim();
  if (path) {
    try {
      value = readFileSync(path, "utf8").trim();
    } catch {
      throw new MissingSetting(`${name}_FILE names a file that can't be read. Fix: correct it in the host's settings.`);
    }
  }
  if (value) return value;
  if (fallback !== undefined && !path) return fallback;
  throw new MissingSetting(`The environment variable ${name} isn't set. Fix: set it in the host's settings.`);
}

const flag = z.enum(["1", "true", "yes", "0", "false", "no", ""]).transform((text) => ["1", "true", "yes"].includes(text));
const port = z.coerce.number().int().min(1).max(65535);

// Only the live site is given a DATABASE_URL, so a host that forgets APP_ENV still gets the strict settings.
const given = process.env.APP_ENV ?? (process.env.VITEST ? "test" : process.env.DATABASE_URL ? "production" : "local");

const Environment = z
  .object({
    APP_ENV: z.enum(["local", "test", "production"]),
    DATABASE_URL: z.string().min(1).optional(),
    APP_DB_NAME: z.string().min(1).default("app"),
    APP_DB_PORT: port.default(5432),
    APP_WEB_PORT: port.default(8000),
    PORT: port.optional(), // what most hosts set
    ADAPTERS_FAKE: flag.optional(),
    API_DOCS: flag.optional(),
    LOG_LEVEL: z.enum(["debug", "info", "warn", "error"]).default("info"),
    TIME_ZONE: z.string().min(1).default("UTC"),
    DB_POOL_SIZE: z.coerce.number().int().min(1).max(200).default(10),
    FILE_MAX_MB: z.coerce.number().int().min(1).max(200).default(20),
    CLIENT_IP_HEADER: z.string().trim().toLowerCase().default(""),
    PROXY_COUNT: z.coerce.number().int().min(1).max(10).default(1),
  })
  .safeParse({ ...process.env, APP_ENV: given });

if (!Environment.success) {
  const wrong = Environment.error.issues.map((issue) => `${issue.path.join(".")} (${issue.message})`).join(", ");
  throw new MissingSetting(`These environment variables aren't right: ${wrong}. Fix: correct them in the host's settings.`);
}
const env = Environment.data;
const live = env.APP_ENV === "production";

if (live && !env.DATABASE_URL) {
  throw new MissingSetting("The environment variable DATABASE_URL isn't set. Fix: set it in the host's settings.");
}
/** For tests/global.ts: the database the test processes, which start after this, copy. */
export const useDatabase = (name: string): void => void (process.env.APP_DB_NAME = name);
// Each test process works in a copy of its own (tests/setup.ts).
/** The address as Postgres's own programs read it, and Django: `sslmode=require` encrypts, and `verify-full` checks the
 * certificate too. By itself this driver would check it in both cases, and refuse the many hosts that sign their own. */
function asPostgresReadsIt(url: string): string {
  return /[?&]sslmode=/.test(url) && !url.includes("uselibpqcompat") ? `${url}&uselibpqcompat=true` : url;
}
const databaseName = env.APP_DB_NAME + (process.env.VITEST_POOL_ID ? `_w${process.env.VITEST_POOL_ID}` : "");
/** The address of a database in this worktree's own Postgres (docker-compose.yml: 127.0.0.1 only, no password). */
export const localDatabase = (name: string): string => `postgres://app@127.0.0.1:${env.APP_DB_PORT}/${name}`;

export const settings = {
  environment: env.APP_ENV,
  live,
  databaseUrl: live && env.DATABASE_URL ? asPostgresReadsIt(env.DATABASE_URL) : localDatabase(databaseName),
  databaseName,
  poolSize: env.DB_POOL_SIZE,
  port: env.PORT ?? env.APP_WEB_PORT,
  host: live ? "0.0.0.0" : "127.0.0.1",
  /** Tests and local runs use each adapter's fake, so they work offline. */
  adaptersFake: env.ADAPTERS_FAKE ?? !live,
  /** The API's description at /api/openapi.json. */
  apiDocs: env.API_DOCS ?? !live,
  logLevel: env.APP_ENV === "test" ? ("silent" as const) : env.LOG_LEVEL,
  /** What "today" means, and when a scheduled job runs. */
  timeZone: env.TIME_ZONE,
  fileMaxBytes: env.FILE_MAX_MB * 1024 ** 2,
  /** Where the host's proxy says who is calling (docs/deploy.md): in a header of its own, or else in X-Forwarded-For,
   * where each of its proxies adds the address before it. */
  clientIpHeader: env.CLIENT_IP_HEADER,
  proxyCount: env.PROXY_COUNT,
};
