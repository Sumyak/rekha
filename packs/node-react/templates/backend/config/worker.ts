/** The worker, which runs the background jobs: `node backend/config/worker.ts` (`make worker`). */
import { loadModules } from "#config/modules.ts";
import { log } from "#modules/core/api.ts";
import { closeDatabase } from "#modules/core/db.ts";
import { declaredJobs, work } from "#modules/core/jobs.ts";

await loadModules();
const stop = await work();
log.info({ jobs: declaredJobs().length }, "The worker is running");
for (const signal of ["SIGTERM", "SIGINT"] as const) {
  process.once(
    signal,
    () =>
      void stop()
        .then(closeDatabase)
        .then(() => process.exit(0)),
  );
}
