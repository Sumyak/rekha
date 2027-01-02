/** The server: `node backend/config/server.ts`. */
import { buildApp } from "#config/app.ts";
import { settings } from "#config/env.ts";
import { closeDatabase } from "#modules/core/db.ts";

const app = await buildApp();
for (const signal of ["SIGTERM", "SIGINT"] as const)
  process.once(
    signal,
    () =>
      void app
        .close()
        .then(closeDatabase)
        .then(() => process.exit(0)),
  );
await app.listen({ port: settings.port, host: settings.host });
