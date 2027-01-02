/** The server: `node backend/config/server.ts`. */
import { buildApp } from "#config/app.ts";
import { settings } from "#config/env.ts";
import { closeDatabase } from "#modules/core/db.ts";

const app = await buildApp();
/** Let the requests that are here end, then stop. A host's proxy keeps its connections open after an answer, and a server
 * waits for an open one: each is closed as it falls idle, or the host would have to kill this process. */
async function stop(): Promise<void> {
  setInterval(() => app.server.closeIdleConnections(), 250).unref();
  await app.close();
  await closeDatabase();
  process.exit(0);
}
for (const signal of ["SIGTERM", "SIGINT"] as const) process.once(signal, () => void stop());
await app.listen({ port: settings.port, host: settings.host });
